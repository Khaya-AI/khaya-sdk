"""BaseApi behaviour shared by every service: error bodies and retries."""

import asyncio

import httpx
import pytest

from khaya.exceptions import APITimeoutError, BadRequestError
from tests._support import BASE_URL, TRANSLATE_URL, make_client

LANGUAGES_URL = f"{BASE_URL}/asr/v1/languages"


class TestFastApiValidationBody:
    BODY = {
        "detail": [
            {"loc": ["query", "terms"], "msg": "At most 100 terms are allowed", "type": "too_long"},
            {"loc": ["body", "model"], "msg": "Invalid model name", "type": "string_pattern"},
        ]
    }

    def test_list_form_422_is_parsed_into_details(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(422, json=self.BODY))
        with pytest.raises(BadRequestError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.status_code == 422
        assert exc.value.message == "Request validation failed"
        assert exc.value.details == [
            {"code": "too_long", "message": "At most 100 terms are allowed", "target": "terms"},
            {"code": "string_pattern", "message": "Invalid model name", "target": "model"},
        ]
        assert "terms: At most 100 terms are allowed" in str(exc.value)

    def test_non_dict_entries_are_skipped(self, respx_mock):
        body = {"detail": ["oops", {"loc": [], "msg": "bad", "type": "x"}]}
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(422, json=body))
        with pytest.raises(BadRequestError) as exc:
            make_client().translate("Hello", "en-tw")
        assert exc.value.details == [{"code": "x", "message": "bad", "target": ""}]


class TestIdempotentTimeouts:
    def test_get_timeout_is_retried(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        route = respx_mock.get(LANGUAGES_URL).mock(
            side_effect=[httpx.ReadTimeout("slow"), httpx.Response(200, json={"languages": []})]
        )
        response = make_client(retry_attempts=2).http_client.request("GET", LANGUAGES_URL)
        assert response.status_code == 200
        assert route.call_count == 2

    def test_get_timeout_on_every_attempt_raises(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        route = respx_mock.get(LANGUAGES_URL).mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(APITimeoutError, match="on every attempt"):
            make_client(retry_attempts=3).http_client.request("GET", LANGUAGES_URL)
        assert route.call_count == 3

    async def test_async_get_timeout_is_retried(self, respx_mock, monkeypatch):
        async def no_sleep(_: float) -> None:
            pass

        monkeypatch.setattr(asyncio, "sleep", no_sleep)
        route = respx_mock.get(LANGUAGES_URL).mock(
            side_effect=[httpx.ReadTimeout("slow"), httpx.Response(200, json={"languages": []})]
        )
        response = await make_client(retry_attempts=2).http_client.arequest("GET", LANGUAGES_URL)
        assert response.status_code == 200
        assert route.call_count == 2

    def test_post_timeout_is_still_not_retried(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(APITimeoutError, match="not retried"):
            make_client(retry_attempts=3).translate("Hello", "en-tw")
        assert route.call_count == 1
