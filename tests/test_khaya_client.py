"""Unit tests for KhayaClient.

All HTTP calls are mocked via the respx_mock fixture. No live API or API key
is required. Integration tests live in test_integration.py.
"""

import asyncio
import json
import warnings

import httpx
import pytest

from khaya import KhayaClient
from khaya.config import Settings
from khaya.exceptions import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    ASRTranscriptionError,
    AuthenticationError,
    BadRequestError,
    InsufficientCreditsError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    TranslationError,
    TTSGenerationError,
    UnsupportedMediaTypeError,
)
from khaya.models import SynthesisResult, TranscriptionResult, TranslationResult, Usage

BASE_URL = "https://api.khaya.ai"
TRANSLATE_URL = f"{BASE_URL}/translate/v1/translate"
TTS_URL = f"{BASE_URL}/tts/v1/synthesize"
ASR_URL = f"{BASE_URL}/asr/v1/transcribe"

# TTS responses must look like audio or the content-type guard rejects them.
WAV_BYTES = b"RIFF$\x00\x00\x00WAVEfmt " + b"\x00" * 24
AUDIO_HEADERS = {"content-type": "audio/wav"}


def make_client(api_key: str = "test-api-key", retry_attempts: int = 1) -> KhayaClient:
    """Return a KhayaClient configured for unit testing (no retries by default)."""
    config = Settings(api_key=api_key, retry_attempts=retry_attempts)
    return KhayaClient(api_key=api_key, config=config)


# ---------------------------------------------------------------------------
# Translation
# ---------------------------------------------------------------------------


class TestTranslate:
    def test_success(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        result = make_client().translate("Hello", "en-tw")
        assert isinstance(result, TranslationResult)
        assert result.text == "Ɛte sɛn?"
        assert result.source_language == "en"
        assert result.target_language == "tw"

    def test_whitespace_only_text_rejected(self):
        with pytest.raises(TranslationError):
            make_client().translate("   ", "eng-twi")

    def test_empty_text_raises_translation_error(self):
        with pytest.raises(TranslationError):
            make_client().translate("", "en-tw")

    def test_empty_pair_raises_translation_error(self):
        with pytest.raises(TranslationError):
            make_client().translate("Hello", "")

    def test_missing_api_key_raises_authentication_error(self):
        with pytest.raises(AuthenticationError):
            make_client(api_key="").translate("Hello", "en-tw")

    def test_401_raises_authentication_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(401, text="Access Denied"))
        with pytest.raises(AuthenticationError):
            make_client().translate("Hello", "en-tw")

    def test_429_raises_rate_limit_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(429, text="Too Many Requests")
        )
        with pytest.raises(RateLimitError):
            make_client().translate("Hello", "en-tw")

    def test_500_raises_api_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(500, text="Internal Server Error")
        )
        with pytest.raises(APIError):
            make_client().translate("Hello", "en-tw")

    def test_platform_object_response_is_parsed(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                200,
                json={"text": "Maakye", "source_language": "eng", "target_language": "twi"},
            )
        )
        result = make_client().translate("Good morning", "eng-twi")
        assert result.text == "Maakye"
        assert (result.source_language, result.target_language) == ("eng", "twi")

    def test_unrecognised_response_shape_raises(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json={"out": 1}))
        with pytest.raises(TranslationError, match="Unexpected translation response"):
            make_client().translate("Hello", "en-tw")

    async def test_async_platform_object_response_is_parsed(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json={"text": "Maakye"})
        )
        assert (await make_client().atranslate("Good morning", "eng-twi")).text == "Maakye"

    def test_request_body_uses_the_text_and_language_fields(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().translate("Hello", "eng-twi")
        assert json.loads(route.calls.last.request.content) == {
            "text": "Hello",
            "source_language": "eng",
            "target_language": "twi",
        }


# ---------------------------------------------------------------------------
# ASR
# ---------------------------------------------------------------------------


class TestUsage:
    GATEWAY_HEADERS = {
        "X-Estimated-Credit-Cost": "4",
        "X-RateLimit-Limit-Minute": "60",
        "X-RateLimit-Remaining-Minute": "59",
        "X-Khaya-Request-Id": "req-1",
        "X-Correlation-ID": "corr-1",
    }

    def test_translate_exposes_usage(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json="Ɛte sɛn?", headers=self.GATEWAY_HEADERS)
        )
        usage = make_client().translate("Hello", "en-tw").usage
        assert usage == Usage(
            estimated_credit_cost=4,
            rate_limit_per_minute=60,
            rate_limit_remaining_minute=59,
            request_id="req-1",
            correlation_id="corr-1",
        )

    def test_synthesize_exposes_usage(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(
                200, content=WAV_BYTES, headers={**AUDIO_HEADERS, **self.GATEWAY_HEADERS}
            )
        )
        assert make_client().synthesize("Hello", "twi").usage.estimated_credit_cost == 4

    def test_transcribe_exposes_usage(self, tmp_path, respx_mock):
        audio = tmp_path / "a.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(200, json={"text": "hi"}, headers=self.GATEWAY_HEADERS)
        )
        assert make_client().transcribe(str(audio), "twi").usage.request_id == "req-1"

    def test_anonymous_key_reports_free_credits(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json="x", headers={"X-Free-Credits-Remaining": "7"})
        )
        usage = make_client().translate("Hello", "en-tw").usage
        assert usage.free_credits_remaining == 7
        assert usage.estimated_credit_cost is None

    def test_no_headers_means_no_usage(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        assert make_client().translate("Hello", "en-tw").usage is None

    def test_malformed_number_is_ignored(self):
        usage = Usage.from_headers({"X-Estimated-Credit-Cost": "n/a", "X-Khaya-Request-Id": "r"})
        assert usage.estimated_credit_cost is None
        assert usage.request_id == "r"


class TestRequestHeaders:
    """The platform authenticates with a Bearer token and 415s a wrong upload type."""

    def test_api_key_is_sent_as_a_bearer_token(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json="Me ho yɛ")
        )
        make_client(api_key="secret-key").translate("How are you", "en-tw")
        headers = route.calls.last.request.headers
        assert headers["authorization"] == "Bearer secret-key"
        assert "ocp-apim-subscription-key" not in headers

    def test_no_authorization_header_without_a_key(self, respx_mock):
        """Unkeyed calls (the public catalogues) must not send an empty Bearer token."""
        route = respx_mock.get(f"{BASE_URL}/tts/v1/languages").mock(
            return_value=httpx.Response(200, json={"languages": {}})
        )
        make_client(api_key="").http_client.request("GET", f"{BASE_URL}/tts/v1/languages")
        assert "authorization" not in route.calls.last.request.headers

    def test_explicit_none_headers_are_tolerated(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().http_client.request("POST", TRANSLATE_URL, json={}, headers=None)
        assert route.calls.last.request.headers["authorization"] == "Bearer test-api-key"

    async def test_async_explicit_none_headers_are_tolerated(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        await make_client().http_client.arequest("POST", TRANSLATE_URL, json={}, headers=None)
        assert route.calls.last.request.headers["authorization"] == "Bearer test-api-key"

    def test_json_requests_still_declare_json(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json="Me ho yɛ")
        )
        make_client().translate("How are you", "en-tw")
        assert route.calls.last.request.headers["content-type"] == "application/json"

    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("clip.wav", "audio/"),
            ("clip.mp3", "audio/"),
            ("clip.mp4", "video/"),
            ("clip.unknownext", "application/octet-stream"),
            ("clip.txt", "application/octet-stream"),
            ("clip", "application/octet-stream"),
        ],
    )
    def test_asr_upload_declares_a_type_the_gateway_accepts(
        self, respx_mock, tmp_path, filename, expected
    ):
        audio = tmp_path / filename
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="me ho ye"))
        make_client().transcribe(str(audio), "twi")
        request = route.calls.last.request
        assert request.headers["content-type"].startswith(expected)
        assert request.headers["authorization"] == "Bearer test-api-key"

    async def test_async_asr_upload_declares_a_type_the_gateway_accepts(self, respx_mock, tmp_path):
        audio = tmp_path / "clip.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="me ho ye"))
        await make_client().atranscribe(str(audio), "twi")
        assert route.calls.last.request.headers["content-type"].startswith("audio/")


class TestTranscribe:
    def test_success(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="me ho ye"))
        result = make_client().transcribe(str(audio), "tw")
        assert isinstance(result, TranscriptionResult)
        assert result.text == "me ho ye"
        assert result.language == "tw"

    def test_file_not_found_raises_asr_error(self):
        with pytest.raises(ASRTranscriptionError):
            make_client().transcribe("nonexistent/path/audio.wav", "tw")

    def test_missing_api_key_raises_authentication_error(self):
        with pytest.raises(AuthenticationError):
            make_client(api_key="").transcribe("any.wav", "tw")

    def test_401_raises_authentication_error(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(401, text="Access Denied"))
        with pytest.raises(AuthenticationError):
            make_client().transcribe(str(audio), "tw")

    def test_500_raises_api_error(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(500, text="Server Error"))
        with pytest.raises(APIError):
            make_client().transcribe(str(audio), "tw")

    def test_v3_structured_body_populates_text(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": "Me ho yɛ."}))
        result = make_client().transcribe(str(audio), "twi")
        assert result.text == "Me ho yɛ."
        assert result.warnings == []
        assert result.timings is None

    def test_api_warnings_are_surfaced(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(
                200,
                json={"text": "Me ho yɛ.", "warnings": ["'tw' is a legacy code."]},
            )
        )
        result = make_client().transcribe(str(audio), "tw")
        assert result.warnings == ["'tw' is a legacy code."]

    def test_v1_bare_string_still_parses(self, respx_mock, tmp_path):
        """A bare JSON string body is still accepted, carrying no envelope."""
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="Me ho yɛ."))
        result = make_client().transcribe(str(audio), "twi")
        assert result.text == "Me ho yɛ."
        assert result.warnings == []

    def test_word_timings_are_parsed(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "text": "Me ho",
                    "timings": {
                        "unit": "seconds",
                        "granularity": "word",
                        "segments": [],
                        "words": [
                            {"word": "Me", "start": 0.0, "end": 0.12},
                            {"word": "ho", "start": 0.12, "end": 0.30},
                        ],
                    },
                },
            )
        )
        result = make_client().transcribe(str(audio), "twi", timestamps="word")
        assert route.calls.last.request.url.params["timestamps"] == "word"
        assert result.timings is not None
        assert result.timings.granularity == "word"
        assert [w.word for w in result.timings.words] == ["Me", "ho"]
        assert result.timings.words[0].end == 0.12

    def test_segment_timings_are_parsed(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "text": "Me ho yɛ.",
                    "timings": {
                        "unit": "seconds",
                        "granularity": "segment",
                        "words": [],
                        "segments": [{"text": "Me ho yɛ.", "start": 0.0, "end": 1.0}],
                    },
                },
            )
        )
        result = make_client().transcribe(str(audio), "twi", timestamps="segment")
        assert result.timings.segments[0].text == "Me ho yɛ."
        assert result.timings.segments[0].end == 1.0

    def test_timestamps_omitted_from_params_when_unset(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": "hi"}))
        make_client().transcribe(str(audio), "twi")
        assert "timestamps" not in route.calls.last.request.url.params

    def test_invalid_timestamps_rejected_before_request(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL)
        with pytest.raises(ASRTranscriptionError, match="word.*segment"):
            make_client().transcribe(str(audio), "twi", timestamps="true")
        assert route.call_count == 0

    def test_language_sent_as_query_param(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="me ho ye"))
        make_client().transcribe(str(audio), "tw")
        assert route.calls[0].request.url.params["language"] == "tw"


# ---------------------------------------------------------------------------
# TTS
# ---------------------------------------------------------------------------


class TestSynthesize:
    def test_success(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        result = make_client().synthesize("Hello", "tw")
        assert isinstance(result, SynthesisResult)
        assert isinstance(result.audio, bytes)
        assert result.language == "tw"

    def test_save_writes_file(self, respx_mock, tmp_path):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        result = make_client().synthesize("Hello", "tw")
        out = tmp_path / "output.wav"
        result.save(str(out))
        assert out.read_bytes() == WAV_BYTES

    def test_speaker_is_sent_as_speaker_id(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        make_client().synthesize("Hello", "twi", speaker="female")
        assert json.loads(route.calls.last.request.content)["speaker_id"] == "female"

    def test_speaker_omitted_from_payload_when_none(self, respx_mock):
        route = respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        make_client().synthesize("Hello", "twi")
        assert "speaker_id" not in json.loads(route.calls.last.request.content)

    @pytest.mark.parametrize("speaker", ["male_low", "male_high", "female", "female_high"])
    def test_every_speaker_reaches_the_api(self, respx_mock, speaker):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        assert make_client().synthesize("Hello", "twi", speaker=speaker).audio == WAV_BYTES

    def test_unknown_speaker_is_left_to_the_api(self, respx_mock):
        body = {
            "detail": {
                "error": "VALIDATION_FAILED",
                "message": "The request payload contains invalid parameters.",
                "details": [
                    {
                        "code": "INVALID_SPEAKER",
                        "message": "Unknown speaker 'robot'. Valid: female, male_high, male_low",
                        "target": "speaker_id",
                    }
                ],
            }
        }
        route = respx_mock.post(TTS_URL).mock(return_value=httpx.Response(400, json=body))
        with pytest.raises(BadRequestError) as exc:
            make_client().synthesize("Hello", "twi", speaker="robot")
        assert json.loads(route.calls.last.request.content)["speaker_id"] == "robot"
        assert exc.value.detail_codes == ["INVALID_SPEAKER"]

    def test_non_audio_200_raises_rather_than_returning_html(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(
                200,
                content=b"<html><head><title>503 Service Unavailable</title></head></html>",
                headers={"content-type": "text/html"},
            )
        )
        with pytest.raises(TTSGenerationError, match="Expected audio"):
            make_client().synthesize("Hello", "twi")

    def test_audio_without_content_type_is_accepted_on_riff_magic(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=httpx.Response(200, content=WAV_BYTES))
        assert make_client().synthesize("Hello", "twi").audio == WAV_BYTES

    def test_whitespace_only_text_rejected(self):
        """The API bills whitespace and returns invented speech."""
        with pytest.raises(TTSGenerationError):
            make_client().synthesize("   \n\t ", "twi")

    def test_save_names_the_missing_directory(self, respx_mock, tmp_path):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        result = make_client().synthesize("Me ho yɛ", "twi")
        missing = tmp_path / "nope" / "out.wav"
        with pytest.raises(TTSGenerationError, match="no such directory"):
            result.save(str(missing))

    def test_empty_text_raises_tts_error(self):
        with pytest.raises(TTSGenerationError):
            make_client().synthesize("", "tw")

    def test_empty_language_raises_tts_error(self):
        with pytest.raises(TTSGenerationError):
            make_client().synthesize("Hello", "")

    def test_missing_api_key_raises_authentication_error(self):
        with pytest.raises(AuthenticationError):
            make_client(api_key="").synthesize("Hello", "tw")

    def test_401_raises_authentication_error(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=httpx.Response(401, text="Access Denied"))
        with pytest.raises(AuthenticationError):
            make_client().synthesize("Hello", "tw")

    def test_429_raises_rate_limit_error(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=httpx.Response(429, text="Too Many Requests"))
        with pytest.raises(RateLimitError):
            make_client().synthesize("Hello", "tw")

    def test_500_raises_api_error(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=httpx.Response(500, text="Server Error"))
        with pytest.raises(APIError):
            make_client().synthesize("Hello", "tw")


# ---------------------------------------------------------------------------
# Retry logic
# ---------------------------------------------------------------------------


class TestRetry:
    def test_retries_configured_times_on_500(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        config = Settings(api_key="test-api-key", retry_attempts=3)
        client = KhayaClient(api_key="test-api-key", config=config)

        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(500, text="Server Error")
        )
        with pytest.raises(APIError):
            client.translate("Hello", "en-tw")

        assert route.call_count == 3

    def test_no_retry_on_401(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        config = Settings(api_key="test-api-key", retry_attempts=3)
        client = KhayaClient(api_key="test-api-key", config=config)

        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(401, text="Access Denied")
        )
        with pytest.raises(AuthenticationError):
            client.translate("Hello", "en-tw")

        assert route.call_count == 1

    def test_succeeds_after_transient_failure(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        config = Settings(api_key="test-api-key", retry_attempts=3)
        client = KhayaClient(api_key="test-api-key", config=config)

        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(500, text="Error"),
                httpx.Response(500, text="Error"),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        result = client.translate("Hello", "en-tw")
        assert result.text == "Ɛte sɛn?"

    def test_retry_after_header_respected(self, respx_mock, monkeypatch):
        sleep_calls = []
        monkeypatch.setattr("time.sleep", lambda d: sleep_calls.append(d))
        config = Settings(api_key="test-api-key", retry_attempts=2)
        client = KhayaClient(api_key="test-api-key", config=config)

        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(429, text="Rate limited", headers={"Retry-After": "5"}),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        result = client.translate("Hello", "en-tw")
        assert result.text == "Ɛte sɛn?"
        assert 5.0 in sleep_calls


# ---------------------------------------------------------------------------
# Context managers
# ---------------------------------------------------------------------------


class TestContextManager:
    def test_sync_context_manager(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        with KhayaClient("test-api-key") as client:
            result = client.translate("Hello", "en-tw")
        assert result.text == "Ɛte sɛn?"

    async def test_async_context_manager(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        async with KhayaClient("test-api-key") as client:
            result = await client.atranslate("Hello", "en-tw")
        assert result.text == "Ɛte sɛn?"


# ---------------------------------------------------------------------------
# API key resolution
# ---------------------------------------------------------------------------


class TestApiKey:
    def test_reads_key_from_environment(self, monkeypatch, respx_mock):
        monkeypatch.setenv("KHAYA_API_KEY", "env-key")
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        KhayaClient().translate("Hello", "en-tw")
        assert route.calls.last.request.headers["Authorization"] == "Bearer env-key"

    def test_explicit_key_beats_environment(self, monkeypatch):
        monkeypatch.setenv("KHAYA_API_KEY", "env-key")
        assert KhayaClient("arg-key").config.api_key == "arg-key"

    def test_no_key_anywhere_raises_on_call(self, monkeypatch):
        monkeypatch.delenv("KHAYA_API_KEY", raising=False)
        with pytest.raises(AuthenticationError, match="API key is required"):
            KhayaClient().translate("Hello", "en-tw")


# ---------------------------------------------------------------------------
# Async API
# ---------------------------------------------------------------------------


class TestAsync:
    async def test_atranslate_success(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        result = await make_client().atranslate("Hello", "en-tw")
        assert isinstance(result, TranslationResult)
        assert result.text == "Ɛte sɛn?"

    async def test_atranslate_empty_text_raises(self):
        with pytest.raises(TranslationError):
            await make_client().atranslate("", "en-tw")

    async def test_atranslate_missing_api_key_raises(self):
        with pytest.raises(AuthenticationError):
            await make_client(api_key="").atranslate("Hello", "en-tw")

    async def test_atranslate_401_raises_authentication_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(401, text="Access Denied"))
        with pytest.raises(AuthenticationError):
            await make_client().atranslate("Hello", "en-tw")

    async def test_atranscribe_success(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="me ho ye"))
        result = await make_client().atranscribe(str(audio), "tw")
        assert isinstance(result, TranscriptionResult)
        assert result.text == "me ho ye"

    async def test_atranscribe_file_not_found_raises(self):
        with pytest.raises(ASRTranscriptionError):
            await make_client().atranscribe("nonexistent/audio.wav", "tw")

    async def test_asynthesize_success(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        result = await make_client().asynthesize("Hello", "tw")
        assert isinstance(result, SynthesisResult)
        assert isinstance(result.audio, bytes)

    async def test_asynthesize_empty_text_raises(self):
        with pytest.raises(TTSGenerationError):
            await make_client().asynthesize("", "tw")

    async def test_asynthesize_missing_api_key_raises(self):
        with pytest.raises(AuthenticationError):
            await make_client(api_key="").asynthesize("Hello", "tw")

    async def test_asynthesize_401_raises_authentication_error(self, respx_mock):
        respx_mock.post(TTS_URL).mock(return_value=httpx.Response(401, text="Access Denied"))
        with pytest.raises(AuthenticationError):
            await make_client().asynthesize("Hello", "tw")

    async def test_async_retry_on_500(self, respx_mock, monkeypatch):
        sleep_calls = []

        async def fake_sleep(d):
            sleep_calls.append(d)

        monkeypatch.setattr(asyncio, "sleep", fake_sleep)
        config = Settings(api_key="test-api-key", retry_attempts=2)
        client = KhayaClient(api_key="test-api-key", config=config)

        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(500, text="Error"),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        result = await client.atranslate("Hello", "en-tw")
        assert result.text == "Ɛte sɛn?"
        assert len(sleep_calls) == 1


# ---------------------------------------------------------------------------
# Transport error retry
# ---------------------------------------------------------------------------


class TestTransportErrorRetry:
    def test_sync_transport_error_retries_then_raises(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        config = Settings(api_key="test-api-key", retry_attempts=2)
        client = KhayaClient(api_key="test-api-key", config=config)

        respx_mock.post(TRANSLATE_URL).mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(APIError, match="Transport error"):
            client.translate("Hello", "en-tw")

    def test_sync_transport_error_succeeds_on_retry(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        config = Settings(api_key="test-api-key", retry_attempts=2)
        client = KhayaClient(api_key="test-api-key", config=config)

        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.ConnectError("refused"),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        result = client.translate("Hello", "en-tw")
        assert result.text == "Ɛte sɛn?"

    async def test_async_transport_error_retries_then_raises(self, respx_mock, monkeypatch):
        async def noop_sleep(_):
            pass

        monkeypatch.setattr(asyncio, "sleep", noop_sleep)
        config = Settings(api_key="test-api-key", retry_attempts=2)
        client = KhayaClient(api_key="test-api-key", config=config)

        respx_mock.post(TRANSLATE_URL).mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(APIError, match="Transport error"):
            await client.atranslate("Hello", "en-tw")

    @pytest.mark.parametrize("timeout", [httpx.ReadTimeout, httpx.WriteTimeout])
    def test_sync_timeout_after_sending_is_not_retried(self, respx_mock, timeout):
        # Every endpoint is a metered POST: the server may have processed it.
        config = Settings(api_key="test-api-key", retry_attempts=3)
        client = KhayaClient(config=config)

        route = respx_mock.post(TTS_URL).mock(side_effect=timeout("timed out"))
        with pytest.raises(APIError, match="timed out after 30s and was not retried") as exc:
            client.synthesize("Maakye", "twi")
        assert route.call_count == 1
        assert exc.value.status_code == 0

    @pytest.mark.parametrize("timeout", [httpx.ReadTimeout, httpx.WriteTimeout])
    async def test_async_timeout_after_sending_is_not_retried(self, respx_mock, timeout):
        config = Settings(api_key="test-api-key", retry_attempts=3)
        client = KhayaClient(config=config)

        route = respx_mock.post(TTS_URL).mock(side_effect=timeout("timed out"))
        with pytest.raises(APIError, match="timed out after 30s and was not retried"):
            await client.asynthesize("Maakye", "twi")
        assert route.call_count == 1

    def test_timeout_message_reports_a_per_request_timeout(self, respx_mock):
        respx_mock.post(TTS_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
        with pytest.raises(APIError, match="timed out after 2s"):
            make_client().http_client.request("POST", TTS_URL, json={}, timeout=2)

    async def test_async_timeout_message_reports_a_per_request_timeout(self, respx_mock):
        respx_mock.post(TTS_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
        with pytest.raises(APIError, match="timed out after 2s"):
            await make_client().http_client.arequest("POST", TTS_URL, json={}, timeout=2)

    def test_connect_timeout_is_still_retried(self, respx_mock, monkeypatch):
        # Nothing reached the server, so a retry cannot bill twice.
        monkeypatch.setattr("time.sleep", lambda _: None)
        config = Settings(api_key="test-api-key", retry_attempts=3)
        client = KhayaClient(config=config)

        route = respx_mock.post(TRANSLATE_URL).mock(side_effect=httpx.ConnectTimeout("slow"))
        with pytest.raises(APIError, match="Transport error"):
            client.translate("Hello", "en-tw")
        assert route.call_count == 3


# ---------------------------------------------------------------------------
# BaseApi context manager
# ---------------------------------------------------------------------------


class TestBaseApiContextManager:
    def test_sync_context_manager_closes_client(self):
        from khaya.config import Settings
        from khaya.services.base_api import BaseApi

        config = Settings(api_key="test-key")
        api = BaseApi(config)
        with api as ctx:
            assert ctx is api
            client = ctx.sync_client  # force creation
        assert client.is_closed

    async def test_async_context_manager_closes_client(self):
        from khaya.config import Settings
        from khaya.services.base_api import BaseApi

        config = Settings(api_key="test-key")
        api = BaseApi(config)
        async with api as ctx:
            assert ctx is api
            client = ctx.async_client  # force creation
        assert client.is_closed


# ---------------------------------------------------------------------------
# Client lifecycle — clients are created lazily so an unused one never leaks
# ---------------------------------------------------------------------------


class TestClientLifecycle:
    def test_clients_are_created_lazily(self):
        api = make_client().http_client
        assert api._sync_client is None
        assert api._async_client is None

    def test_sync_use_never_allocates_an_async_client(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        with KhayaClient("test-api-key") as client:
            client.translate("Hello", "en-tw")
        api = client.http_client
        assert api._sync_client is None
        assert api._async_client is None  # never created, so nothing leaked

    async def test_async_close_also_closes_the_sync_client(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        client = make_client()
        client.translate("Hello", "en-tw")  # creates the sync client
        await client.atranslate("Hello", "en-tw")  # creates the async client
        api = client.http_client
        sync_client, async_client = api._sync_client, api._async_client
        await api.aclose()
        assert sync_client.is_closed
        assert async_client.is_closed

    def test_sync_client_is_usable_again_after_close(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        client = make_client()
        with client:
            client.translate("Hello", "en-tw")
        assert client.translate("Hello", "en-tw").text == "Ɛte sɛn?"

    async def test_async_client_is_usable_again_after_aclose(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        client = make_client()
        async with client:
            await client.atranslate("Hello", "en-tw")
        assert (await client.atranslate("Hello", "en-tw")).text == "Ɛte sɛn?"

    def test_one_client_works_across_event_loops(self, respx_mock):
        # Each asyncio.run() is a new loop; a client bound to the first one
        # failed on the second with "Event loop is closed".
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        client = make_client()
        api = client.http_client
        asyncio.run(client.atranslate("Hello", "en-tw"))
        first = api._async_client
        assert asyncio.run(client.atranslate("Hello", "en-tw")).text == "Ɛte sɛn?"
        assert api._async_client is not first

    async def test_sync_close_warns_about_an_open_async_client(self, respx_mock, caplog):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        client = make_client()
        with client:
            await client.atranslate("Hello", "en-tw")
        assert "cannot close the async HTTP client" in caplog.text
        await client.http_client.aclose()

    def test_sync_close_is_quiet_once_the_async_loop_is_gone(self, respx_mock, caplog):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Ɛte sɛn?"))
        client = make_client()
        asyncio.run(client.atranslate("Hello", "en-tw"))
        client.http_client.close()
        assert caplog.text == ""


# ---------------------------------------------------------------------------
# Request headers
# ---------------------------------------------------------------------------


class TestUserAgent:
    def test_requests_identify_the_sdk_and_its_version(self, respx_mock):
        from khaya import __version__

        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json="Ɛte sɛn?")
        )
        make_client().translate("Hello", "en-tw")
        user_agent = route.calls.last.request.headers["User-Agent"]
        assert user_agent.startswith(f"khaya-python/{__version__} python/")


# ---------------------------------------------------------------------------
# Structured error envelopes
# ---------------------------------------------------------------------------


class TestErrorEnvelope:
    def test_validation_envelope_is_parsed(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                400,
                json={
                    "error": {
                        "code": "VALIDATION_FAILED",
                        "message": "The request payload contains invalid parameters.",
                        "details": [
                            {
                                "code": "UNSUPPORTED_LANGUAGE_PAIR",
                                "message": "Language combination en-zz cannot be used",
                                "target": "language_pair",
                            }
                        ],
                    }
                },
            )
        )
        with pytest.raises(APIError) as exc:
            make_client().translate("Hello", "en-zz")

        err = exc.value
        assert err.code == "VALIDATION_FAILED"
        assert err.message == "The request payload contains invalid parameters."
        assert err.details[0]["target"] == "language_pair"
        assert "en-zz cannot be used" in str(err)

    def test_activity_id_is_surfaced(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                500,
                json={
                    "statusCode": 500,
                    "message": "Internal server error",
                    "activityId": "41d51993-e979-4d99-a8fd-eea93a3d0267",
                },
            )
        )
        with pytest.raises(APIError) as exc:
            make_client().translate("Hello", "en-tw")

        assert exc.value.activity_id == "41d51993-e979-4d99-a8fd-eea93a3d0267"
        assert exc.value.message == "Internal server error"
        assert "41d51993" in str(exc.value)

    def test_statuscode_envelope_on_401(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                401,
                json={
                    "statusCode": 401,
                    "message": "Access denied due to invalid subscription key.",
                },
            )
        )
        with pytest.raises(AuthenticationError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.message == "Access denied due to invalid subscription key."

    def test_html_error_body_is_truncated(self, respx_mock):
        html = "<!DOCTYPE html><html><head><title>Web App - Unavailable</title>" + (
            "<style>" + "x" * 4000 + "</style>"
        )
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(403, text=html, headers={"content-type": "text/html"})
        )
        with pytest.raises(APIError) as exc:
            make_client().synthesize("Hello", "twi")

        assert exc.value.status_code == 403
        assert len(exc.value.message) < 300  # not the whole 4KB document
        # The page title is the signal; the inline CSS is not.
        assert "Web App - Unavailable" in exc.value.message
        assert "x" * 100 not in exc.value.message

    def test_untitled_non_json_body_falls_back_to_snippet(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(
                502, text="upstream connect error", headers={"content-type": "text/plain"}
            )
        )
        with pytest.raises(APIError) as exc:
            make_client(retry_attempts=1).synthesize("Hello", "twi")
        assert "upstream connect error" in exc.value.message


# ---------------------------------------------------------------------------
# Non-JSON success bodies must not escape the SDK exception hierarchy
# ---------------------------------------------------------------------------


class TestNonJsonSuccessBody:
    def test_html_200_raises_api_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                200, text="<html>gateway</html>", headers={"content-type": "text/html"}
            )
        )
        with pytest.raises(APIError, match="Expected a JSON response"):
            make_client().translate("Hello", "en-tw")

    def test_empty_200_raises_api_error(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, content=b""))
        with pytest.raises(APIError):
            make_client().transcribe(str(audio), "tw")

    async def test_async_html_200_raises_api_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                200, text="<html>gateway</html>", headers={"content-type": "text/html"}
            )
        )
        with pytest.raises(APIError, match="Expected a JSON response"):
            await make_client().atranslate("Hello", "en-tw")


# ---------------------------------------------------------------------------
# Retry-After is capped
# ---------------------------------------------------------------------------


class TestRetryAfterCap:
    def test_excessive_retry_after_is_capped(self, respx_mock, monkeypatch):
        from khaya.services.base_api import MAX_RETRY_AFTER_SECONDS

        sleeps = []
        monkeypatch.setattr("time.sleep", lambda d: sleeps.append(d))
        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(429, text="slow down", headers={"Retry-After": "86400"}),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        config = Settings(api_key="test-api-key", retry_attempts=2)
        result = KhayaClient("test-api-key", config=config).translate("Hi", "en-tw")

        assert result.text == "Ɛte sɛn?"
        assert sleeps == [MAX_RETRY_AFTER_SECONDS]

    def test_http_date_retry_after_falls_back_to_backoff(self, respx_mock, monkeypatch):
        sleeps = []
        monkeypatch.setattr("time.sleep", lambda d: sleeps.append(d))
        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(
                    503,
                    text="unavailable",
                    headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"},
                ),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        config = Settings(api_key="test-api-key", retry_attempts=2)
        result = KhayaClient("test-api-key", config=config).translate("Hi", "en-tw")

        assert result.text == "Ɛte sɛn?"
        assert len(sleeps) == 1 and 1.0 <= sleeps[0] <= 2.0  # exponential, not a date

    async def test_async_retry_after_is_capped(self, respx_mock, monkeypatch):
        from khaya.services.base_api import MAX_RETRY_AFTER_SECONDS

        sleeps = []

        async def fake_sleep(d):
            sleeps.append(d)

        monkeypatch.setattr("asyncio.sleep", fake_sleep)
        respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(429, text="slow down", headers={"Retry-After": "86400"}),
                httpx.Response(200, json="Ɛte sɛn?"),
            ]
        )
        config = Settings(api_key="test-api-key", retry_attempts=2)
        result = await KhayaClient("test-api-key", config=config).atranslate("Hi", "en-tw")

        assert result.text == "Ɛte sɛn?"
        assert sleeps == [MAX_RETRY_AFTER_SECONDS]


# ---------------------------------------------------------------------------
# Language codes the API accepts must not be second-guessed by the SDK
# ---------------------------------------------------------------------------


class TestNoClientSideLanguageValidation:
    @pytest.mark.parametrize("pair", ["en-tw", "en-twi", "eng-twi", "xx-yy"])
    def test_no_warning_for_any_language_pair(self, respx_mock, pair):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json="Mema wo akwaaba")
        )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            result = make_client().translate("Good morning", pair)
        assert result.text == "Mema wo akwaaba"

    def test_no_warning_for_unlisted_asr_language(self, respx_mock, tmp_path):
        audio = tmp_path / "test.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="text"))
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            make_client().transcribe(str(audio), "xx")

    def test_no_warning_for_unlisted_tts_language(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            make_client().synthesize("Hello", "xx")


# ---------------------------------------------------------------------------
# Platform gateway error envelope: {"detail": {"error": ..., ...}}
# ---------------------------------------------------------------------------


class TestPlatformErrorEnvelope:
    def test_invalid_key(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                401,
                json={
                    "detail": {
                        "error": "INVALID_API_KEY",
                        "message": "API key not found or revoked",
                    }
                },
            )
        )
        with pytest.raises(AuthenticationError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.code == "INVALID_API_KEY"
        assert exc.value.message == "API key not found or revoked"

    def test_code_stands_in_for_a_missing_message(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(401, json={"detail": {"error": "EMPTY_API_KEY"}})
        )
        with pytest.raises(AuthenticationError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.message == "EMPTY_API_KEY"

    def test_validation_details_and_request_id(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(
                422,
                json={
                    "detail": {
                        "error": "VALIDATION_FAILED",
                        "message": "The request payload contains invalid parameters.",
                        "details": [
                            {
                                "code": "MISSING_LANGUAGE",
                                "message": "No language selected",
                                "target": "language",
                            }
                        ],
                        "request_id": "req-123",
                    }
                },
            )
        )
        with pytest.raises(APIError) as exc:
            make_client().synthesize("Hello", "twi")
        err = exc.value
        assert err.status_code == 422
        assert err.code == "VALIDATION_FAILED"
        assert err.details[0]["target"] == "language"
        assert err.activity_id == "req-123"
        assert "language: No language selected" in str(err)

    def test_insufficient_credits(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                402,
                json={
                    "detail": {
                        "error": "INSUFFICIENT_CREDITS",
                        "balance": 3,
                        "estimated_cost": 10,
                        "top_up_url": "https://khaya.ai/billing",
                    }
                },
            )
        )
        with pytest.raises(InsufficientCreditsError) as exc:
            make_client(retry_attempts=3).translate("Hello", "en-tw")
        assert exc.value.code == "INSUFFICIENT_CREDITS"
        assert "balance 3" in exc.value.message
        assert "~10" in exc.value.message
        assert "https://khaya.ai/billing" in exc.value.message
        assert route.call_count == 1  # topping up is the only fix; retrying is not

    def test_insufficient_credits_is_an_api_error(self):
        assert issubclass(InsufficientCreditsError, APIError)

    def test_payload_too_large(self, tmp_path, respx_mock):
        audio = tmp_path / "big.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        route = respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(
                413,
                json={
                    "detail": {
                        "error": "REQUEST_TOO_LARGE",
                        "message": "Request body exceeds the maximum allowed size",
                    }
                },
                headers={"X-Khaya-Request-Id": "req-413"},
            )
        )
        with pytest.raises(PayloadTooLargeError) as exc:
            make_client(retry_attempts=3).transcribe(str(audio), "twi")
        assert exc.value.status_code == 413
        assert exc.value.code == "REQUEST_TOO_LARGE"
        assert exc.value.activity_id == "req-413"  # from the header; the body has none
        assert route.call_count == 1

    def test_unsupported_media_type_is_typed_and_not_retried(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                415,
                json={
                    "detail": {
                        "error": "UNSUPPORTED_MEDIA_TYPE",
                        "message": "Content-Type must be application/json",
                        "request_id": "req-415",
                    }
                },
            )
        )
        with pytest.raises(UnsupportedMediaTypeError) as exc:
            make_client(retry_attempts=3).translate("Hello", "en-tw")
        assert exc.value.status_code == 415
        assert exc.value.code == "UNSUPPORTED_MEDIA_TYPE"
        assert exc.value.activity_id == "req-415"
        assert route.call_count == 1

    def test_server_error_is_retried_then_typed(self, monkeypatch, respx_mock):
        monkeypatch.setattr("khaya.services.base_api.time.sleep", lambda _: None)
        route = respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                503, json={"detail": {"error": "SYSTEM_ERROR", "request_id": "req-503"}}
            )
        )
        with pytest.raises(ServerError) as exc:
            make_client(retry_attempts=2).translate("Hello", "en-tw")
        assert exc.value.status_code == 503
        assert exc.value.code == "SYSTEM_ERROR"
        assert exc.value.activity_id == "req-503"
        assert route.call_count == 2

    @pytest.mark.parametrize("cls", [PayloadTooLargeError, UnsupportedMediaTypeError, ServerError])
    def test_new_errors_are_api_errors(self, cls):
        assert issubclass(cls, APIError)

    def test_new_errors_are_exported(self):
        import khaya

        for name in ("PayloadTooLargeError", "UnsupportedMediaTypeError", "ServerError", "Usage"):
            assert name in khaya.__all__
            assert hasattr(khaya, name)

    def test_rate_limit(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                429,
                json={
                    "detail": {
                        "error": "RATE_LIMIT_EXCEEDED",
                        "violated_limit": "rate_limit_per_minute",
                        "retry_after_seconds": 12,
                    }
                },
                headers={"Retry-After": "12"},
            )
        )
        with pytest.raises(RateLimitError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.code == "RATE_LIMIT_EXCEEDED"
        assert exc.value.message == "Rate limit exceeded: rate_limit_per_minute (Retry-After: 12s)"
        assert "Retry-After: 12s" in exc.value.message

    @pytest.mark.parametrize("code", ["ROUTE_NOT_ALLOWED", "SIGNUP_REQUIRED"])
    def test_forbidden(self, respx_mock, code):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(403, json={"detail": {"error": code, "message": "no"}})
        )
        with pytest.raises(APIError) as exc:
            make_client().translate("Hello", "en-tw")
        assert (exc.value.status_code, exc.value.code) == (403, code)

    def test_unsupported_media_type(self, respx_mock, tmp_path):
        audio = tmp_path / "clip.wav"
        audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(
                415,
                json={
                    "detail": {
                        "error": "UNSUPPORTED_MEDIA_TYPE",
                        "message": "Content-Type must be audio/*, video/*, or application/octet-stream",
                    }
                },
            )
        )
        with pytest.raises(UnsupportedMediaTypeError) as exc:
            make_client().transcribe(str(audio), "twi")
        assert exc.value.code == "UNSUPPORTED_MEDIA_TYPE"

    def test_string_detail(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(404, json={"detail": "Not Found"})
        )
        with pytest.raises(APIError) as exc:
            make_client().translate("Hello", "en-tw")
        assert (exc.value.status_code, exc.value.message) == (404, "Not Found")

    def test_upstream_502_is_retried(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        route = respx_mock.post(TRANSLATE_URL).mock(
            side_effect=[
                httpx.Response(
                    502, json={"detail": {"error": "UPSTREAM_ERROR", "request_id": "r1"}}
                ),
                httpx.Response(200, json="Maakye"),
            ]
        )
        assert make_client(retry_attempts=2).translate("Hello", "en-tw").text == "Maakye"
        assert route.call_count == 2


# ---------------------------------------------------------------------------
# Error classes by cause
# ---------------------------------------------------------------------------


class TestErrorClasses:
    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            (400, BadRequestError),
            (422, BadRequestError),
            (403, PermissionDeniedError),
            (404, NotFoundError),
        ],
    )
    def test_status_maps_to_its_own_class(self, respx_mock, status, expected):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(status, json={"detail": {"error": "X", "message": "no"}})
        )
        with pytest.raises(expected) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.status_code == status

    def test_unmapped_status_is_a_plain_api_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(418, json={}))
        with pytest.raises(APIError) as exc:
            make_client().translate("Hello", "en-tw")
        assert type(exc.value) is APIError

    def test_connection_failure_is_a_connection_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(APIConnectionError) as exc:
            make_client().translate("Hello", "en-tw")
        assert not isinstance(exc.value, APITimeoutError)
        assert exc.value.status_code == 0

    @pytest.mark.parametrize("timeout", [httpx.ReadTimeout, httpx.ConnectTimeout])
    def test_timeout_is_a_timeout_error(self, respx_mock, timeout):
        respx_mock.post(TRANSLATE_URL).mock(side_effect=timeout("slow"))
        with pytest.raises(APITimeoutError):
            make_client().translate("Hello", "en-tw")

    async def test_async_timeout_is_a_timeout_error(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(APITimeoutError):
            await make_client().atranslate("Hello", "en-tw")

    @pytest.mark.parametrize(
        ("header", "expected"),
        [("12", 12.0), ("Wed, 21 Oct 2026 07:28:00 GMT", None), (None, None)],
    )
    def test_rate_limit_error_carries_retry_after(self, respx_mock, header, expected):
        headers = {"Retry-After": header} if header else {}
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(429, headers=headers))
        with pytest.raises(RateLimitError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.retry_after == expected

    def test_none_text_is_a_service_error_not_an_attribute_error(self):
        client = make_client()
        with pytest.raises(TranslationError):
            client.translate(None, "en-tw")  # type: ignore[arg-type]
        with pytest.raises(TTSGenerationError):
            client.synthesize(None, "twi")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Per-call timeout
# ---------------------------------------------------------------------------


def _timeout_sent(route) -> dict:
    return route.calls.last.request.extensions["timeout"]


class TestPerCallTimeout:
    def test_sync_methods_send_the_call_timeout(self, respx_mock, tmp_path):
        audio = tmp_path / "a.wav"
        audio.write_bytes(WAV_BYTES)
        translate = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        tts = respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        asr = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": "x"}))
        client = make_client()

        client.translate("Hello", "en-tw", timeout=2.5)
        client.synthesize("Maakye", "twi", timeout=90)
        client.transcribe(str(audio), "twi", timeout=120)

        assert _timeout_sent(translate)["read"] == 2.5
        assert _timeout_sent(tts)["read"] == 90
        assert _timeout_sent(asr)["read"] == 120

    async def test_async_methods_send_the_call_timeout(self, respx_mock, tmp_path):
        audio = tmp_path / "a.wav"
        audio.write_bytes(WAV_BYTES)
        translate = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        tts = respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
        )
        asr = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": "x"}))
        client = make_client()

        await client.atranslate("Hello", "en-tw", timeout=2.5)
        await client.asynthesize("Maakye", "twi", timeout=90)
        await client.atranscribe(str(audio), "twi", timeout=120)

        assert _timeout_sent(translate)["read"] == 2.5
        assert _timeout_sent(tts)["read"] == 90
        assert _timeout_sent(asr)["read"] == 120

    def test_without_one_the_settings_timeout_applies(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        KhayaClient(config=Settings(api_key="k", timeout=7.5)).translate("Hello", "en-tw")
        assert _timeout_sent(route)["read"] == 7.5


# ---------------------------------------------------------------------------
# ASR audio input: path, bytes or file object
# ---------------------------------------------------------------------------


class TestAsrAudioInput:
    AUDIO = b"RIFF\x00\x00\x00\x00WAVE"

    def _route(self, respx_mock):
        return respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": "hi"}))

    @pytest.mark.parametrize("wrap", [bytes, bytearray, memoryview])
    def test_bytes_are_uploaded_as_an_octet_stream(self, respx_mock, wrap):
        route = self._route(respx_mock)
        assert make_client().transcribe(wrap(self.AUDIO), "twi").text == "hi"
        request = route.calls.last.request
        assert request.content == self.AUDIO
        assert request.headers["content-type"] == "application/octet-stream"

    async def test_async_accepts_bytes(self, respx_mock):
        route = self._route(respx_mock)
        assert (await make_client().atranscribe(self.AUDIO, "twi")).text == "hi"
        assert route.calls.last.request.content == self.AUDIO

    def test_path_object_is_accepted(self, respx_mock, tmp_path):
        route = self._route(respx_mock)
        audio = tmp_path / "clip.wav"
        audio.write_bytes(self.AUDIO)
        make_client().transcribe(audio, "twi")
        assert route.calls.last.request.content == self.AUDIO

    def test_open_file_takes_its_type_from_its_name(self, respx_mock, tmp_path):
        route = self._route(respx_mock)
        audio = tmp_path / "clip.mp3"
        audio.write_bytes(self.AUDIO)
        with open(audio, "rb") as f:
            make_client().transcribe(f, "twi")
        request = route.calls.last.request
        assert request.content == self.AUDIO
        assert request.headers["content-type"] == "audio/mpeg"

    def test_in_memory_file_is_accepted(self, respx_mock):
        import io

        route = self._route(respx_mock)
        make_client().transcribe(io.BytesIO(self.AUDIO), "twi")
        request = route.calls.last.request
        assert request.content == self.AUDIO
        assert request.headers["content-type"] == "application/octet-stream"

    def test_text_mode_file_is_rejected(self, respx_mock):
        import io

        with pytest.raises(ASRTranscriptionError, match="binary mode"):
            make_client().transcribe(io.StringIO("not audio"), "twi")  # type: ignore[arg-type]

    @pytest.mark.parametrize("empty", [b"", "file"])
    def test_empty_audio_is_rejected_before_any_request(self, respx_mock, tmp_path, empty):
        route = self._route(respx_mock)
        if empty == "file":
            empty = tmp_path / "empty.wav"
            empty.write_bytes(b"")
        with pytest.raises(ASRTranscriptionError, match="Audio is empty"):
            make_client().transcribe(empty, "twi")
        assert route.call_count == 0

    @pytest.mark.parametrize("bad", [None, 42])
    def test_other_types_are_rejected(self, bad):
        with pytest.raises(ASRTranscriptionError, match="must be a path, bytes"):
            make_client().transcribe(bad, "twi")

    def test_old_keyword_still_works_with_a_deprecation_warning(self, respx_mock, tmp_path):
        route = self._route(respx_mock)
        audio = tmp_path / "clip.wav"
        audio.write_bytes(self.AUDIO)
        with pytest.warns(DeprecationWarning, match="audio_file_path is deprecated"):
            make_client().transcribe(audio_file_path=str(audio), language="twi")
        assert route.calls.last.request.content == self.AUDIO

    def test_both_names_at_once_is_an_error(self):
        with (
            pytest.warns(DeprecationWarning),
            pytest.raises(ASRTranscriptionError, match="not both"),
        ):
            make_client().transcribe(self.AUDIO, "twi", audio_file_path="clip.wav")
