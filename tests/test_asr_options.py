"""ASR model and key terms."""

import logging

import httpx
import pytest

from khaya.exceptions import ASRTranscriptionError
from khaya.services.asr import MAX_KEY_TERM_LENGTH, MAX_KEY_TERMS
from tests._support import ASR_URL, WAV_BYTES, make_client

REPLY = {"text": "Kasapreko ne Fine Milk wɔ Melcom", "model": "birim-asr@2"}


@pytest.fixture
def route(respx_mock):
    return respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json=REPLY))


def params(route) -> httpx.QueryParams:
    return route.calls.last.request.url.params


class TestKeyTerms:
    def test_terms_are_repeated_query_parameters(self, route):
        make_client().transcribe(WAV_BYTES, "twi", key_terms=["Kasapreko", "Fan Milk", "Melcom"])
        assert params(route).get_list("terms") == ["Kasapreko", "Fan Milk", "Melcom"]
        assert "terms=Kasapreko&terms=Fan+Milk&terms=Melcom" in str(route.calls.last.request.url)

    def test_nothing_new_is_sent_by_default(self, route):
        make_client().transcribe(WAV_BYTES, "twi")
        assert dict(params(route)) == {"language": "twi"}

    def test_empty_list_sends_nothing(self, route):
        make_client().transcribe(WAV_BYTES, "twi", key_terms=[])
        assert "terms" not in params(route)

    def test_terms_are_stripped(self, route):
        make_client().transcribe(WAV_BYTES, "twi", key_terms=(" Melcom ",))
        assert params(route).get_list("terms") == ["Melcom"]

    def test_limits_are_allowed_exactly(self, route):
        terms = [f"t{i}".ljust(MAX_KEY_TERM_LENGTH, "x") for i in range(MAX_KEY_TERMS)]
        make_client().transcribe(WAV_BYTES, "twi", key_terms=terms)
        assert len(params(route).get_list("terms")) == MAX_KEY_TERMS

    @pytest.mark.parametrize(
        ("key_terms", "message"),
        [
            ("Kasapreko", "must be a list of strings"),
            (["ok", 3], "must be a list of strings"),
            (["ok", "  "], "must not contain empty terms"),
            ([f"t{i}" for i in range(MAX_KEY_TERMS + 1)], "At most 100 key terms"),
            (["x" * (MAX_KEY_TERM_LENGTH + 1)], "at most 64 characters"),
        ],
    )
    def test_malformed_terms_are_rejected_before_uploading(self, respx_mock, key_terms, message):
        # Over the limits the gateway resets the upload instead of answering.
        upload = respx_mock.post(ASR_URL)
        with pytest.raises(ASRTranscriptionError, match=message):
            make_client().transcribe(WAV_BYTES, "twi", key_terms=key_terms)
        assert not upload.called

    async def test_async_sends_terms_and_model(self, route):
        result = await make_client().atranscribe(
            WAV_BYTES, "twi", model="birim-asr", key_terms=["Melcom"]
        )
        assert params(route).get_list("terms") == ["Melcom"]
        assert params(route)["model"] == "birim-asr"
        assert result.model == "birim-asr@2"


class TestModel:
    def test_model_is_a_query_parameter(self, route):
        make_client().transcribe(WAV_BYTES, "twi", model="birim-asr")
        assert params(route)["model"] == "birim-asr"

    def test_body_confirms_the_model(self, route, caplog):
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().transcribe(WAV_BYTES, "twi", model="birim-asr")
        assert result.model == "birim-asr@2"
        assert caplog.records == []

    def test_header_wins(self, respx_mock):
        respx_mock.post(ASR_URL).mock(
            return_value=httpx.Response(200, json=REPLY, headers={"X-Model": "birim-asr@3"})
        )
        assert make_client().transcribe(WAV_BYTES, "twi").model == "birim-asr@3"

    def test_unconfirmed_model_is_logged(self, respx_mock, caplog):
        respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json="me ho yɛ"))
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().transcribe(WAV_BYTES, "twi", model="birim-asr")
        assert result.model is None
        assert "Could not confirm model 'birim-asr'" in caplog.text

    def test_blank_model_is_rejected(self, respx_mock):
        upload = respx_mock.post(ASR_URL)
        with pytest.raises(ASRTranscriptionError, match="model must be"):
            make_client().transcribe(WAV_BYTES, "twi", model=" ")
        assert not upload.called
