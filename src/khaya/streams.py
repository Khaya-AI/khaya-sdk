"""Speech received while it is generated."""

import logging
import os
import secrets
import struct
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from types import TracebackType
from typing import BinaryIO

from khaya.exceptions import TTSGenerationError
from khaya.models import Usage
from khaya.services.base_api import AsyncByteStream, ByteStream

logger = logging.getLogger(__name__)

# A streamed WAV header is sent before the length is known, so both of its
# size fields hold this placeholder.
_UNKNOWN_SIZE = 0xFFFFFFFF


def fix_wav_sizes(file: BinaryIO) -> None:
    """Write the real RIFF and data sizes into a streamed WAV file.

    Only placeholder sizes (``0xFFFFFFFF`` or 0) are replaced, so a complete
    WAV file is left as it is. Anything that is not WAV is left alone.
    """
    file.seek(0)
    header = file.read(12)
    if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return
    end = file.seek(0, os.SEEK_END)
    _patch(file, 4, end - 8)
    offset = 12
    while offset + 8 <= end:
        file.seek(offset)
        chunk_id = file.read(4)
        (size,) = struct.unpack("<I", file.read(4))
        if chunk_id == b"data":
            _patch(file, offset + 4, end - offset - 8)
            return
        offset += 8 + size + (size & 1)


def _patch(file: BinaryIO, position: int, size: int) -> None:
    file.seek(position)
    (current,) = struct.unpack("<I", file.read(4))
    if current in (_UNKNOWN_SIZE, 0):
        file.seek(position)
        file.write(struct.pack("<I", min(size, _UNKNOWN_SIZE)))


def _write_error(path: str, error: OSError) -> TTSGenerationError:
    parent = os.path.dirname(os.path.abspath(path))
    hint = "" if os.path.isdir(parent) else f" (no such directory: {parent})"
    return TTSGenerationError(f"Could not write audio to {path!r}{hint}", 400)


def _partial_path(path: str) -> str:
    """A unique file beside ``path``, so the final rename stays on one disk."""
    return f"{path}.{secrets.token_hex(4)}.part"


def _discard(partial: str) -> None:
    try:
        os.remove(partial)
    except FileNotFoundError:
        pass


@dataclass(frozen=True)
class StreamHeaders:
    """What the response headers say about a stream."""

    model: str | None
    audio_format: str | None
    usage: Usage | None


class _StreamInfo:
    """Fields read from the response headers. None until the stream is open."""

    language: str
    model: str | None = None
    audio_format: str | None = None
    usage: Usage | None = None

    def _set(self, headers: StreamHeaders) -> None:
        self.model, self.audio_format, self.usage = (
            headers.model,
            headers.audio_format,
            headers.usage,
        )

    def _check_unread(self, consumed: bool) -> None:
        if consumed:
            raise TTSGenerationError("This stream has already been read", 400)


class SynthesisStream(_StreamInfo):
    """Speech from `KhayaClient.synthesize_stream()`, received as it is generated.

    Use it in a ``with`` block. The request is sent when the block opens (or at
    the first iteration), so an API error is raised there, before any audio.
    A stream can be read once: iterate over it or call `save`.

    Attributes:
        language: Language code used for synthesis.
        model: The model that answered, from ``X-Model``, or None if the
            response does not say.
        audio_format: The format of the audio (``"wav"``, ``"mp3"`` or
            ``"ogg"``). Streamed WAV is 16-bit PCM, and a chunk can end halfway
            through a sample.
        usage: Credit cost and rate limit headers, or None if none were sent.

    Example::

        with khaya.synthesize_stream(text, "twi", audio_format="mp3") as stream:
            for chunk in stream:
                player.feed(chunk)
    """

    def __init__(
        self, language: str, opener: Callable[[], tuple[ByteStream, StreamHeaders]]
    ) -> None:
        self.language = language
        self._opener = opener
        self._source: ByteStream | None = None
        self._consumed = False

    def open(self) -> "SynthesisStream":
        """Send the request and wait for the response headers. Idempotent."""
        if self._source is None:
            self._source, headers = self._opener()
            self._set(headers)
        return self

    def __enter__(self) -> "SynthesisStream":
        return self.open()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def __iter__(self) -> Iterator[bytes]:
        """Yield the audio in chunks as it arrives.

        Raises:
            APIConnectionError: If the connection drops mid-stream. Never
                retried: the request has been billed.
            APITimeoutError: If no chunk arrives within ``timeout``.
        """
        self._check_unread(self._consumed)
        self._consumed = True
        source = self.open()._source
        assert source is not None
        try:
            yield from source.iter_bytes()
        finally:
            self.close()

    def save(self, path: str) -> None:
        """Write the whole stream to a file.

        The audio goes to a temporary file beside ``path``, which replaces
        ``path`` only once the stream is complete: if the request fails or
        the stream breaks, an existing file at ``path`` is left as it was. A
        streamed WAV header carries placeholder sizes; they are corrected
        before the move, so the file plays in any player.

        Raises:
            TTSGenerationError: If the destination cannot be written.
            APIError: If the request fails or the stream breaks.
        """
        partial = _partial_path(path)
        saved = False
        try:
            with open(partial, "x+b") as file:
                for chunk in self:
                    file.write(chunk)
                fix_wav_sizes(file)
            os.replace(partial, path)
            saved = True
        except OSError as e:
            raise _write_error(path, e) from e
        finally:
            if not saved:
                _discard(partial)

    def close(self) -> None:
        """Close the connection. Safe to call more than once."""
        if self._source is not None:
            self._source.close()


class AsyncSynthesisStream(_StreamInfo):
    """Async version of `SynthesisStream`, from `KhayaClient.asynthesize_stream()`.

    Example::

        async with khaya.asynthesize_stream(text, "twi", audio_format="mp3") as stream:
            async for chunk in stream:
                player.feed(chunk)
    """

    def __init__(
        self,
        language: str,
        opener: Callable[[], Awaitable[tuple[AsyncByteStream, StreamHeaders]]],
    ) -> None:
        self.language = language
        self._opener = opener
        self._source: AsyncByteStream | None = None
        self._consumed = False

    async def open(self) -> "AsyncSynthesisStream":
        """Send the request and wait for the response headers. Idempotent."""
        if self._source is None:
            self._source, headers = await self._opener()
            self._set(headers)
        return self

    async def __aenter__(self) -> "AsyncSynthesisStream":
        return await self.open()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        """Yield the audio in chunks as it arrives. See `SynthesisStream.__iter__`."""
        self._check_unread(self._consumed)
        self._consumed = True
        source = (await self.open())._source
        assert source is not None
        try:
            async for chunk in source.iter_bytes():
                yield chunk
        finally:
            await self.aclose()

    async def save(self, path: str) -> None:
        """Write the whole stream to a file. See `SynthesisStream.save`."""
        partial = _partial_path(path)
        saved = False
        try:
            with open(partial, "x+b") as file:
                async for chunk in self:
                    file.write(chunk)
                fix_wav_sizes(file)
            os.replace(partial, path)
            saved = True
        except OSError as e:
            raise _write_error(path, e) from e
        finally:
            if not saved:
                _discard(partial)

    async def aclose(self) -> None:
        """Close the connection. Safe to call more than once."""
        if self._source is not None:
            await self._source.aclose()
