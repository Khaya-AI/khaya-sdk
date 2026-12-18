"""Shared constants and helpers for the unit tests."""

from khaya import KhayaClient
from khaya.config import Settings

BASE_URL = "https://api.khaya.ai"
TRANSLATE_URL = f"{BASE_URL}/translate/v1/translate"
TTS_URL = f"{BASE_URL}/tts/v1/synthesize"
ASR_URL = f"{BASE_URL}/asr/v1/transcribe"

# TTS responses must look like audio or the content-type guard rejects them.
WAV_BYTES = b"RIFF$\x00\x00\x00WAVEfmt " + b"\x00" * 24
AUDIO_HEADERS = {"content-type": "audio/wav"}


def make_client(api_key: str = "test-api-key", retry_attempts: int = 1) -> KhayaClient:
    """Return a KhayaClient configured for unit testing (no retries by default)."""
    return KhayaClient(config=Settings(api_key=api_key, retry_attempts=retry_attempts))


def validation_error(code: str, target: str, message: str = "Invalid.") -> dict[str, object]:
    """The platform's 400 body for a rejected parameter."""
    return {
        "detail": {
            "error": "VALIDATION_FAILED",
            "message": "The request payload contains invalid parameters.",
            "details": [{"code": code, "message": message, "target": target}],
        }
    }
