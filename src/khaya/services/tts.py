import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from khaya.exceptions import AuthenticationError, TTSGenerationError
from khaya.models import AudioFormat, SynthesisResult, Usage
from khaya.services.base_api import AsyncByteStream, BaseApi, ByteStream
from khaya.services.metadata import answering_model
from khaya.streams import AsyncSynthesisStream, StreamHeaders, SynthesisStream
from khaya.utils import check_authentication

logger = logging.getLogger(__name__)

# TTS never decodes JSON, so decode_json()'s non-JSON guard never runs here:
# without this, a gateway HTML error page served as a 200 is saved as a .wav.
_WAV_MAGIC = b"RIFF"

# The API sends MP3 as audio/mp3, not the standard audio/mpeg; both are read.
_FORMATS: dict[str, str] = {
    "audio/wav": "wav",
    "audio/wave": "wav",
    "audio/x-wav": "wav",
    "audio/vnd.wave": "wav",
    "audio/mp3": "mp3",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
}


@dataclass(frozen=True)
class _Request:
    """One synthesis request, checked and ready to send."""

    language: str
    payload: dict[str, Any]
    model: str | None
    audio_format: str | None

    def describe(self) -> str:
        # For logs: never the text itself.
        return (
            f"{len(self.payload['text'])} chars, language={self.language}, "
            f"speaker={self.payload.get('speaker_id')}, model={self.model}, "
            f"format={self.audio_format}"
        )


def _build_request(
    text: str,
    language: str,
    speaker: str | None,
    model: str | None,
    audio_format: AudioFormat | None,
    tone_marks: bool,
) -> _Request:
    # .strip(): whitespace-only text is billed and returns invented speech.
    if not isinstance(text, str) or not text.strip() or not language:
        raise TTSGenerationError("Text and language are required", 400)
    for name, value in (("model", model), ("audio_format", audio_format)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise TTSGenerationError(f"{name} must be a non-empty string", 400)
    if not isinstance(tone_marks, bool):
        raise TTSGenerationError("tone_marks must be True or False", 400)
    # Voices, models and formats are not checked here: they depend on the model
    # and language, and the API rejects an unknown one, naming the valid ones.
    payload: dict[str, Any] = {"text": text, "language": language}
    if speaker is not None:
        # The wire field is speaker_id. Sending "speaker" is silently dropped:
        # the voice never changes and no error is raised.
        payload["speaker_id"] = speaker
    if model is not None:
        payload["model"] = model
    if audio_format is not None:
        payload["format"] = audio_format
    if tone_marks:
        payload["tone_marks"] = True
    return _Request(language, payload, model, audio_format)


def audio_format_of(headers: Mapping[str, str], first_bytes: bytes = b"") -> str | None:
    """The audio format a response carries, from its Content-Type or WAV magic."""
    media = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media in _FORMATS:
        return _FORMATS[media]
    if media.startswith("audio/"):
        return media.removeprefix("audio/")
    return "wav" if first_bytes.startswith(_WAV_MAGIC) else None


def check_audio_format(requested: str | None, received: str | None) -> None:
    """Log when the API answered in another format than the one asked for.

    An environment that does not support ``format`` ignores it and returns WAV.
    """
    if requested is not None and received != requested:
        logger.warning(
            "Requested %s audio but the API returned %s. This API environment may not "
            "support audio_format.",
            requested,
            received or "an unknown format",
        )


def is_audio(headers: Mapping[str, str], first_bytes: bytes) -> bool:
    return headers.get("content-type", "").startswith("audio/") or first_bytes.startswith(
        _WAV_MAGIC
    )


def _audio_from(response: httpx.Response, request: _Request) -> SynthesisResult:
    content_type = response.headers.get("content-type", "")
    if not is_audio(response.headers, response.content):
        snippet = " ".join(response.text.split())[:200]
        raise TTSGenerationError(
            f"Expected audio but received {content_type or 'an unknown content type'!r}: {snippet}",
            response.status_code,
        )
    audio_format = audio_format_of(response.headers, response.content)
    check_audio_format(request.audio_format, audio_format)
    return SynthesisResult(
        audio=response.content,
        language=request.language,
        usage=Usage.from_headers(response.headers),
        model=answering_model(response.headers, request.model),
        audio_format=audio_format,
    )


def _stream_headers(source: ByteStream | AsyncByteStream, request: _Request) -> StreamHeaders:
    audio_format = audio_format_of(source.headers)
    check_audio_format(request.audio_format, audio_format)
    return StreamHeaders(
        model=answering_model(source.headers, request.model),
        audio_format=audio_format,
        usage=Usage.from_headers(source.headers),
    )


def _not_audio(source: ByteStream | AsyncByteStream, body: bytes) -> TTSGenerationError:
    content_type = source.headers.get("content-type") or "an unknown content type"
    snippet = " ".join(body.decode("utf-8", "replace").split())[:200]
    return TTSGenerationError(
        f"Expected audio but received {content_type!r}: {snippet}", source.status_code
    )


def _stream_payload(request: _Request) -> dict[str, Any]:
    return {**request.payload, "stream": True}


class TtsService:
    def __init__(self, http_client: BaseApi) -> None:
        self.http_client = http_client
        self.endpoint = http_client.config.endpoints["tts"]

    @check_authentication
    def synthesize(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> SynthesisResult:
        """Convert text to speech in an African language.

        Args:
            text: The text to synthesize.
            language: The language code (e.g. ``"twi"`` for Asante Twi).
            speaker: Voice, e.g. ``"female"``. Voices depend on the model and
                language; ``client.speakers(language, model=...)`` lists them.
                Omit it for the API default.
            model: The model to use, e.g. ``"volta-tts"``. Omit it for the
                API default.
            audio_format: ``"wav"``, ``"mp3"`` or ``"ogg"``. Omit it for the
                API default, WAV.
            tone_marks: Read typed tone marks (á high, à low) and treat words
                in ``{ }`` as English. Needs a model that supports it, such as
                ``"volta-tts"``; otherwise the API rejects the request with
                ``TONE_MARKS_UNSUPPORTED``.
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            SynthesisResult with raw audio bytes, its format, the model that
            answered and a save() helper.

        Raises:
            TTSGenerationError: If text or language are empty, an option has
                the wrong type, or the response body is not audio.
            AuthenticationError: If no API key is configured.
            BadRequestError: If the API rejects an option, e.g. an unknown
                voice (``INVALID_SPEAKER`` in ``detail_codes``).
            APIError: On other HTTP errors from the API.
        """
        request = _build_request(text, language, speaker, model, audio_format, tone_marks)
        logger.debug("Synthesizing %s", request.describe())
        response: httpx.Response = self.http_client.request(
            "POST", self.endpoint, json=request.payload, timeout=timeout
        )
        result = _audio_from(response, request)
        logger.debug("Synthesis complete: %d audio bytes", len(result.audio))
        return result

    @check_authentication
    async def asynthesize(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> SynthesisResult:
        """Async version of synthesize."""
        request = _build_request(text, language, speaker, model, audio_format, tone_marks)
        logger.debug("Synthesizing %s", request.describe())
        response: httpx.Response = await self.http_client.arequest(
            "POST", self.endpoint, json=request.payload, timeout=timeout
        )
        result = _audio_from(response, request)
        logger.debug("Synthesis complete: %d audio bytes", len(result.audio))
        return result

    def synthesize_stream(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> SynthesisStream:
        """Synthesize speech and receive the audio as it is generated.

        Takes the same arguments as `synthesize`. The request is sent when
        the returned stream is opened. ``timeout`` bounds the wait for the
        first chunk and between chunks, not the whole stream.

        Raises:
            TTSGenerationError: If text or language are empty or an option
                has the wrong type (at the call), or the response is not
                audio (when the stream opens).
            AuthenticationError: If no API key is configured.
            APIError: On HTTP errors, when the stream opens.
        """
        request = self._stream_request(text, language, speaker, model, audio_format, tone_marks)

        def opener() -> tuple[ByteStream, StreamHeaders]:
            logger.debug("Streaming synthesis: %s", request.describe())
            source = self.http_client.open_stream(
                "POST", self.endpoint, json=_stream_payload(request), timeout=timeout
            )
            # Closed on any failure, including an error or interrupt while the
            # body of a non-audio response is read.
            opened = False
            try:
                if not is_audio(source.headers, b""):
                    raise _not_audio(source, source.read())
                headers = _stream_headers(source, request)
                opened = True
                return source, headers
            finally:
                if not opened:
                    source.close()

        return SynthesisStream(language, opener)

    def asynthesize_stream(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> AsyncSynthesisStream:
        """Async version of synthesize_stream. Open it with ``async with``."""
        request = self._stream_request(text, language, speaker, model, audio_format, tone_marks)

        async def opener() -> tuple[AsyncByteStream, StreamHeaders]:
            logger.debug("Streaming synthesis: %s", request.describe())
            source = await self.http_client.aopen_stream(
                "POST", self.endpoint, json=_stream_payload(request), timeout=timeout
            )
            # Closed on any failure, including cancellation mid-read.
            opened = False
            try:
                if not is_audio(source.headers, b""):
                    raise _not_audio(source, await source.read())
                headers = _stream_headers(source, request)
                opened = True
                return source, headers
            finally:
                if not opened:
                    await source.aclose()

        return AsyncSynthesisStream(language, opener)

    def _stream_request(
        self,
        text: str,
        language: str,
        speaker: str | None,
        model: str | None,
        audio_format: AudioFormat | None,
        tone_marks: bool,
    ) -> _Request:
        # Checked at the call, like synthesize(), rather than when the stream opens.
        if not self.http_client.config.api_key:
            raise AuthenticationError("API key is required", 401)
        return _build_request(text, language, speaker, model, audio_format, tone_marks)
