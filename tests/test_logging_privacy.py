"""No text, terms or key in the SDK's logs, at any level (PRINCIPLES §5)."""

import logging

import httpx
import pytest

from khaya import CustomTerms
from khaya.exceptions import ServerError
from tests._support import (
    ASR_URL,
    BASE_URL,
    TRANSLATE_URL,
    TTS_URL,
    WAV_BYTES,
    make_client,
)

KEY = "sk-secret-key-123"
TEXT = "Confidential patient note"
TERM = "Kwame Nkrumah Clinic"
PHRASE = "Approved consent wording"


@pytest.fixture
def debug_log(caplog):
    with caplog.at_level(logging.DEBUG, logger="khaya"):
        yield caplog


def assert_private(log) -> None:
    for secret in (KEY, TEXT, TERM, PHRASE):
        assert secret not in log.text, f"{secret!r} was logged"


def test_translate(respx_mock, debug_log):
    # Unreadable custom terms come back quoted in warnings.
    body = {"text": "x", "warnings": [f"Could not read glossary entry {TERM!r}"]}
    respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json=body))
    terms = CustomTerms(phrases={PHRASE: "x"}, glossary={TERM: "y"}, keep=[TERM])
    make_client(KEY).translate(TEXT, "eng-twi", model="pra-mt", custom_terms=terms)
    assert "Translating" in debug_log.text
    assert_private(debug_log)


def test_transcribe(respx_mock, debug_log):
    respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": TEXT}))
    make_client(KEY).transcribe(WAV_BYTES, "twi", key_terms=[TERM])
    assert "1 key terms" in debug_log.text
    assert_private(debug_log)


def test_synthesize_and_stream(respx_mock, debug_log):
    respx_mock.post(TTS_URL).mock(
        return_value=httpx.Response(200, content=b"RIFF", headers={"content-type": "audio/wav"})
    )
    client = make_client(KEY)
    client.synthesize(TEXT, "twi", model="volta-tts")
    with client.synthesize_stream(TEXT, "twi") as stream:
        list(stream)
    assert "Synthesizing" in debug_log.text
    assert_private(debug_log)


def test_retries_and_errors(respx_mock, debug_log, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    respx_mock.post(TRANSLATE_URL).mock(
        side_effect=[httpx.ConnectError("refused"), httpx.Response(500, json={"detail": "boom"})]
    )
    with pytest.raises(ServerError):
        make_client(KEY, retry_attempts=2).translate(TEXT, "eng-twi")
    assert "retrying" in debug_log.text
    assert_private(debug_log)


def test_discovery(respx_mock, debug_log):
    respx_mock.get(f"{BASE_URL}/tts/v1/speakers").mock(
        return_value=httpx.Response(200, json={"speakers": []})
    )
    make_client(KEY).speakers("twi")
    assert_private(debug_log)
