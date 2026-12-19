import logging
import mimetypes
import os
import warnings
from collections.abc import Sequence
from typing import Any, BinaryIO, Literal

import httpx

from khaya.exceptions import ASRTranscriptionError
from khaya.models import SegmentTiming, Timings, TranscriptionResult, Usage, WordTiming
from khaya.services.base_api import BaseApi, decode_json
from khaya.services.metadata import answering_model
from khaya.utils import check_authentication

logger = logging.getLogger(__name__)

Granularity = Literal["word", "segment"]

# A path, the audio itself, or a file object opened in binary mode.
AudioInput = str | os.PathLike[str] | bytes | bytearray | memoryview | BinaryIO

# The gateway's limits on key terms. Checked here because the gateway rejects
# an oversized list before reading the upload: the client then sees the
# connection reset mid-upload, not the gateway's 422.
MAX_KEY_TERMS = 100
MAX_KEY_TERM_LENGTH = 64


def _content_type(audio_file_path: str) -> str:
    """Pick the upload Content-Type from the file extension.

    The gateway accepts only ``audio/*``, ``video/*`` and
    ``application/octet-stream`` (anything else is a 415), so an extension that
    maps to some other type, or to none, falls back to the octet-stream.
    """
    guessed, _ = mimetypes.guess_type(audio_file_path)
    if guessed is not None and guessed.startswith(("audio/", "video/")):
        return guessed
    return "application/octet-stream"


def _read_audio(audio_file_path: str) -> bytes:
    try:
        with open(audio_file_path, "rb") as audio_file:
            data = audio_file.read()
    except FileNotFoundError as e:
        raise ASRTranscriptionError(f"Audio file not found: {audio_file_path}", 400) from e
    logger.debug("Loaded %d bytes from audio file", len(data))
    return data


def _load_audio(audio: AudioInput | None, audio_file_path: str | None) -> tuple[bytes, str]:
    """Return the audio bytes and the Content-Type to upload them with."""
    if audio_file_path is not None:
        warnings.warn(
            "audio_file_path is deprecated; pass the path as the first argument (audio)",
            DeprecationWarning,
            stacklevel=5,
        )
        if audio is not None:
            raise ASRTranscriptionError("Pass audio or audio_file_path, not both", 400)
        audio = audio_file_path

    name: object = None
    if isinstance(audio, bytes | bytearray | memoryview):
        data = bytes(audio)
    elif isinstance(audio, str | os.PathLike):
        name = os.fspath(audio)
        data = _read_audio(name)
    else:
        read = getattr(audio, "read", None)
        if read is None:
            raise ASRTranscriptionError(
                f"audio must be a path, bytes or a binary file object, got {type(audio).__name__}",
                400,
            )
        data = read()
        if not isinstance(data, bytes):
            raise ASRTranscriptionError("Audio file object must be opened in binary mode", 400)
        name = getattr(audio, "name", None)
    # An empty upload is billed and transcribes to nothing.
    if not data:
        raise ASRTranscriptionError("Audio is empty", 400)
    # Bytes carry no file name, so they go up as an octet-stream.
    return data, _content_type(name if isinstance(name, str) else "")


def _key_terms(key_terms: Sequence[str]) -> list[str]:
    # A bare string would be sent one letter per term.
    if isinstance(key_terms, str) or not all(isinstance(t, str) for t in key_terms):
        raise ASRTranscriptionError("key_terms must be a list of strings", 400)
    terms = [term.strip() for term in key_terms]
    if not all(terms):
        raise ASRTranscriptionError("key_terms must not contain empty terms", 400)
    if len(terms) > MAX_KEY_TERMS:
        raise ASRTranscriptionError(
            f"At most {MAX_KEY_TERMS} key terms are allowed, got {len(terms)}", 400
        )
    if any(len(term) > MAX_KEY_TERM_LENGTH for term in terms):
        raise ASRTranscriptionError(
            f"Each key term must be at most {MAX_KEY_TERM_LENGTH} characters", 400
        )
    return terms


def _params(
    language: str,
    timestamps: Granularity | None,
    model: str | None,
    key_terms: Sequence[str] | None,
) -> dict[str, str | list[str]]:
    if timestamps is not None and timestamps not in ("word", "segment"):
        raise ASRTranscriptionError(
            f"timestamps must be 'word' or 'segment', got {timestamps!r}", 400
        )
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ASRTranscriptionError("model must be a non-empty string", 400)
    params: dict[str, str | list[str]] = {"language": language}
    if timestamps is not None:
        params["timestamps"] = timestamps
    if model is not None:
        params["model"] = model
    if key_terms is not None and (terms := _key_terms(key_terms)):
        # httpx repeats the parameter once per term: terms=a&terms=b.
        params["terms"] = terms
    return params


def _timings(raw: dict[str, Any] | None) -> Timings | None:
    if not raw:
        return None
    return Timings(
        unit=raw.get("unit", "seconds"),
        granularity=raw.get("granularity", ""),
        words=[WordTiming(**w) for w in raw.get("words", [])],
        segments=[SegmentTiming(**s) for s in raw.get("segments", [])],
    )


def _to_result(response: httpx.Response, language: str, model: str | None) -> TranscriptionResult:
    """Build a result from either shape the API returns.

    The API returns ``{"text": ..., "warnings": [...], "timings": {...}}``; a
    bare JSON string is also accepted and carries neither warnings nor timings.
    """
    body = decode_json(response)
    usage = Usage.from_headers(response.headers)
    if isinstance(body, str):
        confirmed = answering_model(response.headers, model)
        return TranscriptionResult(text=body, language=language, usage=usage, model=confirmed)

    warnings = list(body.get("warnings", []))
    for warning in warnings:
        logger.warning("API advisory: %s", warning)
    return TranscriptionResult(
        text=body.get("text", ""),
        language=language,
        warnings=warnings,
        timings=_timings(body.get("timings")),
        usage=usage,
        model=answering_model(response.headers, model, body.get("model")),
    )


class AsrService:
    def __init__(self, http_client: BaseApi) -> None:
        self.http_client = http_client
        self.endpoint = http_client.config.endpoints["asr"]

    @check_authentication
    def transcribe(
        self,
        audio: AudioInput | None = None,
        language: str = "twi",
        timestamps: Granularity | None = None,
        *,
        model: str | None = None,
        key_terms: Sequence[str] | None = None,
        timeout: float | None = None,
        audio_file_path: str | None = None,
    ) -> TranscriptionResult:
        """Convert speech to text from an audio file.

        Args:
            audio: Path to the audio file, the audio as bytes, or a file
                object opened in binary mode.
            language: The spoken language code (e.g. ``"twi"`` for Twi).
            timestamps: Request alignment data — ``"word"`` or ``"segment"``.
            model: The model to use, e.g. ``"birim-asr"``. Omit it for the
                API default.
            key_terms: Words likely to be spoken, such as brand, product,
                place or customer names, so the model spells them correctly.
                Hints, not guarantees. At most 100 terms of 64 characters,
                but only about 25 fit the model's prompt, so put the most
                important first.
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.
            audio_file_path: Deprecated name for a path passed as ``audio``.

        Returns:
            TranscriptionResult with the transcribed text, any API warnings,
            and timings when requested.

        Raises:
            ASRTranscriptionError: If the file does not exist, the audio is
                empty, timestamps is not a valid granularity, or key_terms is
                malformed or over the limits.
            AuthenticationError: If no API key is configured.
            APIError: On HTTP errors from the API.
        """
        params = _params(language, timestamps, model, key_terms)
        logger.debug(
            "Transcribing audio (language=%s, timestamps=%s, model=%s, %d key terms)",
            language,
            timestamps,
            model,
            len(params.get("terms", [])),
        )
        data, content_type = _load_audio(audio, audio_file_path)
        response: httpx.Response = self.http_client.request(
            "POST",
            self.endpoint,
            params=params,
            content=data,
            headers={"Content-Type": content_type},
            timeout=timeout,
        )
        return _to_result(response, language, model)

    @check_authentication
    async def atranscribe(
        self,
        audio: AudioInput | None = None,
        language: str = "twi",
        timestamps: Granularity | None = None,
        *,
        model: str | None = None,
        key_terms: Sequence[str] | None = None,
        timeout: float | None = None,
        audio_file_path: str | None = None,
    ) -> TranscriptionResult:
        """Async version of transcribe."""
        params = _params(language, timestamps, model, key_terms)
        logger.debug(
            "Transcribing audio (language=%s, timestamps=%s, model=%s, %d key terms)",
            language,
            timestamps,
            model,
            len(params.get("terms", [])),
        )
        data, content_type = _load_audio(audio, audio_file_path)
        response: httpx.Response = await self.http_client.arequest(
            "POST",
            self.endpoint,
            params=params,
            content=data,
            headers={"Content-Type": content_type},
            timeout=timeout,
        )
        return _to_result(response, language, model)
