"""Every error code the new services return (handoff §10), as the SDK raises it."""

import httpx
import pytest

from khaya import CustomTerms
from khaya.exceptions import AuthenticationError, BadRequestError, ServerError
from tests._support import (
    ASR_URL,
    TRANSLATE_URL,
    TTS_URL,
    WAV_BYTES,
    make_client,
    validation_error,
)


def translate(client):
    return client.translate("Hi", "eng-twi", custom_terms=CustomTerms(keep=["Kofi"]))


def synthesize(client):
    return client.synthesize("Maakye", "twi", model="volta-tts", tone_marks=True)


def transcribe(client):
    return client.transcribe(WAV_BYTES, "twi", key_terms=["Melcom"])


@pytest.mark.parametrize(
    ("url", "call", "code", "target"),
    [
        (TRANSLATE_URL, translate, "UNSUPPORTED_MODEL", "model"),
        (TTS_URL, synthesize, "UNSUPPORTED_MODEL", "model"),
        (TRANSLATE_URL, translate, "UNSUPPORTED_LANGUAGE", "target_language"),
        (TTS_URL, synthesize, "UNSUPPORTED_LANGUAGE", "language"),
        (TRANSLATE_URL, translate, "UNSUPPORTED_LANGUAGE_PAIR", "target_language"),
        (TRANSLATE_URL, translate, "UNSUPPORTED_OPTION", "custom_terms"),
        (TRANSLATE_URL, translate, "CUSTOM_TERMS_TOO_LARGE", "custom_terms"),
        (TTS_URL, synthesize, "INVALID_SPEAKER", "speaker_id"),
        (TTS_URL, synthesize, "TONE_MARKS_UNSUPPORTED", "tone_marks"),
        (TTS_URL, synthesize, "TEXT_TOO_LONG", "text"),
    ],
)
def test_validation_codes_are_bad_requests(respx_mock, url, call, code, target):
    route = respx_mock.post(url).mock(
        return_value=httpx.Response(400, json=validation_error(code, target, "Explained."))
    )
    with pytest.raises(BadRequestError) as exc:
        call(make_client(retry_attempts=3))
    assert route.call_count == 1  # never retried
    assert exc.value.status_code == 400
    assert exc.value.code == "VALIDATION_FAILED"
    assert exc.value.detail_codes == [code]
    assert f"{target}: Explained. ({code})" in str(exc.value)


def test_gateway_invalid_request_is_a_bad_request(respx_mock):
    body = {"detail": {"error": "INVALID_REQUEST", "message": "At most 100 terms are allowed"}}
    route = respx_mock.post(ASR_URL).mock(return_value=httpx.Response(422, json=body))
    with pytest.raises(BadRequestError) as exc:
        transcribe(make_client(retry_attempts=3))
    assert route.call_count == 1
    assert (exc.value.status_code, exc.value.code) == (422, "INVALID_REQUEST")
    assert exc.value.message == "At most 100 terms are allowed"


AUTH_503 = {
    "detail": {
        "error": "SERVICE_UNAVAILABLE",
        "message": "Authentication service temporarily unavailable",
    }
}


def test_intermittent_auth_503_is_retried(respx_mock, monkeypatch):
    # Seen on staging for a valid key; the next call succeeded.
    monkeypatch.setattr("time.sleep", lambda _: None)
    route = respx_mock.post(TRANSLATE_URL).mock(
        side_effect=[httpx.Response(503, json=AUTH_503), httpx.Response(200, json="Maakye")]
    )
    assert make_client(retry_attempts=2).translate("Good morning", "eng-twi").text == "Maakye"
    assert route.call_count == 2


def test_persistent_auth_503_is_a_server_error_not_a_bad_key(respx_mock, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(503, json=AUTH_503))
    with pytest.raises(ServerError) as exc:
        make_client(retry_attempts=2).translate("Good morning", "eng-twi")
    assert not isinstance(exc.value, AuthenticationError)
    assert exc.value.code == "SERVICE_UNAVAILABLE"
