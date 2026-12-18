"""Model, language and voice discovery."""

import httpx
import pytest

from khaya import KhayaClient, Language, ModelCatalogue
from khaya.config import Settings
from khaya.exceptions import APIError, AuthenticationError
from tests._support import BASE_URL, make_client


def url(service_root: str, path: str) -> str:
    return f"{BASE_URL}/{service_root}/v1/{path}"


class TestModels:
    @pytest.mark.parametrize(
        ("service", "root"), [("translation", "translate"), ("asr", "asr"), ("tts", "tts")]
    )
    def test_each_service(self, respx_mock, service, root):
        respx_mock.get(url(root, "models")).mock(
            return_value=httpx.Response(
                200, json={"models": ["multi", "volta-tts"], "default": "multi"}
            )
        )
        assert make_client().models(service) == ModelCatalogue(["multi", "volta-tts"], "multi")

    def test_null_default_and_empty_list(self, respx_mock):
        respx_mock.get(url("translate", "models")).mock(
            return_value=httpx.Response(200, json={"models": [], "default": None})
        )
        assert make_client().models("translation") == ModelCatalogue([], None)

    @pytest.mark.parametrize(
        "body",
        [{"default": "x"}, {"models": "multi", "default": None}, {"models": [], "default": 3}, []],
    )
    def test_malformed_body(self, respx_mock, body):
        respx_mock.get(url("tts", "models")).mock(return_value=httpx.Response(200, json=body))
        with pytest.raises(APIError, match="Unexpected models response"):
            make_client().models("tts")

    def test_unknown_service(self, respx_mock):
        with pytest.raises(APIError, match="service must be one of translation, asr, tts"):
            make_client().models("ocr")  # type: ignore[arg-type]

    async def test_async(self, respx_mock):
        respx_mock.get(url("asr", "models")).mock(
            return_value=httpx.Response(200, json={"models": ["birim-asr"], "default": "birim-asr"})
        )
        assert (await make_client().amodels("asr")).default == "birim-asr"

    def test_needs_a_key(self):
        with pytest.raises(AuthenticationError):
            KhayaClient(config=Settings(api_key=None)).models("tts")


class TestLanguages:
    def test_translation_maps_code_to_name(self, respx_mock):
        respx_mock.get(url("translate", "languages")).mock(
            return_value=httpx.Response(200, json={"languages": {"eng": "English", "hau": "Hausa"}})
        )
        assert make_client().languages("translation") == [
            Language("eng", "English"),
            Language("hau", "Hausa"),
        ]

    def test_asr_lists_objects(self, respx_mock):
        respx_mock.get(url("asr", "languages")).mock(
            return_value=httpx.Response(
                200, json={"languages": [{"code": "twi", "name": "Twi"}, {"code": "lin"}]}
            )
        )
        assert make_client().languages("asr") == [Language("twi", "Twi"), Language("lin", "lin")]

    def test_tts_maps_name_to_code(self, respx_mock):
        respx_mock.get(url("tts", "languages")).mock(
            return_value=httpx.Response(200, json={"languages": {"Asante Twi": "twi"}})
        )
        assert make_client().languages("tts") == [Language("twi", "Asante Twi")]

    def test_model_is_a_query_parameter(self, respx_mock):
        route = respx_mock.get(url("translate", "languages")).mock(
            return_value=httpx.Response(200, json={"languages": {}})
        )
        assert make_client().languages("translation", model="pra-mt") == []
        assert route.calls.last.request.url.params["model"] == "pra-mt"

    def test_no_model_sends_no_parameter(self, respx_mock):
        route = respx_mock.get(url("tts", "languages")).mock(
            return_value=httpx.Response(200, json={"languages": {}})
        )
        make_client().languages("tts")
        assert not route.calls.last.request.url.params

    def test_blank_model_is_rejected(self, respx_mock):
        with pytest.raises(APIError, match="model must be"):
            make_client().languages("tts", model="")

    @pytest.mark.parametrize("body", [{"languages": "twi"}, {"languages": [{"name": "Twi"}]}, {}])
    def test_malformed_body(self, respx_mock, body):
        respx_mock.get(url("asr", "languages")).mock(return_value=httpx.Response(200, json=body))
        with pytest.raises(APIError, match="Unexpected languages response"):
            make_client().languages("asr")

    async def test_async(self, respx_mock):
        respx_mock.get(url("tts", "languages")).mock(
            return_value=httpx.Response(200, json={"languages": {"Lingala": "lin"}})
        )
        assert await make_client().alanguages("tts", model="volta-tts") == [
            Language("lin", "Lingala")
        ]


class TestSpeakers:
    def test_voices_for_a_language_and_model(self, respx_mock):
        route = respx_mock.get(url("tts", "speakers")).mock(
            return_value=httpx.Response(
                200, json={"speakers": ["female", "female_high", "male_low", "male_high"]}
            )
        )
        voices = make_client().speakers("twi", model="volta-tts")
        assert "female_high" in voices
        assert dict(route.calls.last.request.url.params) == {
            "language": "twi",
            "model": "volta-tts",
        }

    def test_grouped_voices_are_flattened(self, respx_mock):
        respx_mock.get(url("tts", "speakers")).mock(
            return_value=httpx.Response(
                200, json={"speakers": {"Multilingual": ["female"], "x": 1}}
            )
        )
        assert make_client().speakers("twi") == ["female"]

    def test_malformed_body(self, respx_mock):
        respx_mock.get(url("tts", "speakers")).mock(
            return_value=httpx.Response(200, json={"speakers": "female"})
        )
        with pytest.raises(APIError, match="Unexpected speakers response"):
            make_client().speakers("twi")

    async def test_async(self, respx_mock):
        respx_mock.get(url("tts", "speakers")).mock(
            return_value=httpx.Response(200, json={"speakers": ["female"]})
        )
        assert await make_client().aspeakers("twi") == ["female"]

    def test_get_timeouts_are_retried(self, respx_mock, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _: None)
        route = respx_mock.get(url("tts", "speakers")).mock(
            side_effect=[
                httpx.ReadTimeout("cold start"),
                httpx.Response(200, json={"speakers": []}),
            ]
        )
        assert make_client(retry_attempts=2).speakers("twi") == []
        assert route.call_count == 2


def test_roots_follow_the_base_url():
    settings = Settings(api_key="k", base_url="https://example.test/")
    assert settings.roots["asr"] == "https://example.test/asr/v1"
    assert settings.endpoints["asr"] == "https://example.test/asr/v1/transcribe"
