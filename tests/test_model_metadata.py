"""Which model answered: the ``model`` field and its warnings."""

import logging

import httpx
import pytest

from khaya.exceptions import APIError, BadRequestError
from khaya.services.metadata import answering_model
from tests._support import (
    ASR_URL,
    AUDIO_HEADERS,
    TRANSLATE_URL,
    TTS_URL,
    WAV_BYTES,
    make_client,
    validation_error,
)


class TestAnsweringModel:
    def test_header_wins_over_body(self):
        assert answering_model({"X-Model": "birim-asr@2"}, None, "birim-asr@1") == "birim-asr@2"

    def test_body_is_the_fallback(self):
        assert answering_model({}, None, "birim-asr@2") == "birim-asr@2"

    def test_non_string_body_value_is_ignored(self):
        assert answering_model({}, None, 3) is None

    def test_nothing_requested_logs_nothing(self, caplog):
        with caplog.at_level(logging.WARNING, logger="khaya"):
            assert answering_model({}, None) is None
        assert caplog.records == []

    def test_unconfirmed_request_is_logged(self, caplog):
        with caplog.at_level(logging.WARNING, logger="khaya"):
            assert answering_model({}, "volta-tts") is None
        assert "Could not confirm model 'volta-tts'" in caplog.text

    def test_version_suffix_still_matches(self, caplog):
        with caplog.at_level(logging.WARNING, logger="khaya"):
            assert answering_model({"X-Model": "pra-mt@1"}, "pra-mt") == "pra-mt@1"
        assert caplog.records == []

    def test_other_model_is_logged(self, caplog):
        with caplog.at_level(logging.WARNING, logger="khaya"):
            answering_model({"X-Model": "multi@3"}, "volta-tts")
        assert "answered with 'multi@3'" in caplog.text


class TestResultsCarryTheModel:
    def test_translation(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(
                200, json={"text": "Maakye"}, headers={"X-Model": "pra-mt@1"}
            )
        )
        assert make_client().translate("Good morning", "eng-twi").model == "pra-mt@1"

    def test_transcription_from_body(self, respx_mock, tmp_path):
        audio = tmp_path / "a.wav"
        audio.write_bytes(WAV_BYTES)
        respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(200, json={"text": "me ho yɛ", "model": "birim-asr@2"})
        )
        assert make_client().transcribe(str(audio), "twi").model == "birim-asr@2"

    def test_synthesis(self, respx_mock):
        respx_mock.post(TTS_URL).mock(
            return_value=httpx.Response(
                200, content=WAV_BYTES, headers={**AUDIO_HEADERS, "X-Model": "volta-tts@1"}
            )
        )
        assert make_client().synthesize("Maakye", "twi").model == "volta-tts@1"

    def test_absent_without_a_header(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Maakye"))
        assert make_client().translate("Good morning", "en-tw").model is None


class TestDetailCodes:
    def test_reason_codes_are_listed(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(400, json=validation_error("UNSUPPORTED_MODEL", "model"))
        )
        with pytest.raises(BadRequestError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.code == "VALIDATION_FAILED"
        assert exc.value.detail_codes == ["UNSUPPORTED_MODEL"]
        assert "model: Invalid. (UNSUPPORTED_MODEL)" in str(exc.value)

    def test_details_without_codes_are_skipped(self):
        error = APIError("bad", 400, details=[{"message": "no code"}, {"code": "X"}])
        assert error.detail_codes == ["X"]
