"""Translation request format, warnings, model and custom terms."""

import json
import logging

import httpx
import pytest

from khaya import CustomTerms
from khaya.exceptions import TranslationError
from tests._support import TRANSLATE_URL, make_client

LEGACY_WARNING = "Language code 'en' is a legacy code. Please update to 'eng'."


def sent(route: object) -> dict[str, object]:
    return json.loads(route.calls.last.request.content)  # type: ignore[attr-defined]


class TestRequestFormat:
    def test_default_pair_is_split(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        result = make_client().translate("Hello")
        assert sent(route) == {"text": "Hello", "source_language": "en", "target_language": "tw"}
        # As passed, not as the API normalised them.
        assert (result.source_language, result.target_language) == ("en", "tw")

    def test_direct_pair_without_english(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().translate("Ina kwana?", "hau-yor")
        assert sent(route)["source_language"] == "hau"
        assert sent(route)["target_language"] == "yor"

    def test_only_the_first_hyphen_splits(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().translate("Hello", "eng-xon-x")
        assert sent(route)["target_language"] == "xon-x"

    @pytest.mark.parametrize("pair", ["entw", "en-", "-tw"])
    def test_pair_without_both_sides_is_rejected_before_sending(self, respx_mock, pair):
        route = respx_mock.post(TRANSLATE_URL)
        with pytest.raises(TranslationError, match="<source>-<target>") as exc:
            make_client().translate("Hello", pair)
        assert exc.value.status_code == 400
        assert not route.called

    def test_non_string_pair_is_rejected(self):
        with pytest.raises(TranslationError, match="must be a string"):
            make_client().translate("Hello", ("en", "tw"))  # type: ignore[arg-type]

    async def test_async_uses_the_same_body(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        await make_client().atranslate("Hello", "eng-twi")
        assert sent(route) == {"text": "Hello", "source_language": "eng", "target_language": "twi"}


class TestWarnings:
    def test_api_warnings_reach_the_result(self, respx_mock, caplog):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json={"text": "Maakye", "warnings": [LEGACY_WARNING]})
        )
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().translate("Good morning", "en-tw")
        assert result.warnings == [LEGACY_WARNING]
        # Logged as a count: warnings can quote a custom term.
        assert "1 advisories" in caplog.text
        assert LEGACY_WARNING not in caplog.text

    def test_non_string_warnings_are_stringified(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json={"text": "x", "warnings": [{"code": "W"}]})
        )
        assert make_client().translate("Hi", "eng-twi").warnings == ["{'code': 'W'}"]

    def test_missing_or_malformed_warnings_mean_none(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json={"text": "x", "warnings": "oops"})
        )
        assert make_client().translate("Hi", "eng-twi").warnings == []

    def test_bare_string_body_has_no_warnings(self, respx_mock):
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        assert make_client().translate("Hi", "eng-twi").warnings == []


class TestModel:
    def test_model_is_sent_only_when_set(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().translate("Hello", "eng-twi")
        assert "model" not in sent(route)
        make_client().translate("Hello", "eng-twi", model="pra-mt")
        assert sent(route)["model"] == "pra-mt"

    @pytest.mark.parametrize("model", ["", "  ", 3])
    def test_blank_or_non_string_model_is_rejected(self, respx_mock, model):
        route = respx_mock.post(TRANSLATE_URL)
        with pytest.raises(TranslationError, match="model must be"):
            make_client().translate("Hello", "eng-twi", model=model)
        assert not route.called

    def test_confirmed_model_is_reported(self, respx_mock, caplog):
        respx_mock.post(TRANSLATE_URL).mock(
            return_value=httpx.Response(200, json={"text": "x"}, headers={"X-Model": "pra-mt@1"})
        )
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().translate("Hello", "eng-twi", model="pra-mt")
        assert result.model == "pra-mt@1"
        assert caplog.records == []

    def test_dropped_model_is_logged(self, respx_mock, caplog):
        # An environment without model selection answers 200 with its default.
        respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json={"text": "x"}))
        with caplog.at_level(logging.WARNING, logger="khaya"):
            result = make_client().translate("Hello", "eng-twi", model="pra-mt")
        assert result.model is None
        assert "Could not confirm model 'pra-mt'" in caplog.text

    async def test_async_sends_model_and_terms(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        terms = CustomTerms(keep=["Kofi Annan"])
        await make_client().atranslate("Hello", "eng-twi", model="pra-mt", custom_terms=terms)
        assert sent(route)["model"] == "pra-mt"
        assert sent(route)["custom_terms"] == {"keep": ["Kofi Annan"]}


class TestCustomTerms:
    def test_all_lists_are_sent(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        terms = CustomTerms(
            phrases={"Good morning.": "Maakye!"},
            glossary={"pineapple": "aborɔbɛ"},
            keep=("Kofi Annan",),
        )
        make_client().translate("Hi", "eng-twi", model="pra-mt", custom_terms=terms)
        assert sent(route)["custom_terms"] == {
            "phrases": {"Good morning.": "Maakye!"},
            "glossary": {"pineapple": "aborɔbɛ"},
            "keep": ["Kofi Annan"],
        }

    def test_empty_lists_are_left_out(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().translate(
            "Hi", "eng-twi", model="pra-mt", custom_terms=CustomTerms(glossary={"a": "b"})
        )
        assert sent(route)["custom_terms"] == {"glossary": {"a": "b"}}

    def test_empty_terms_send_nothing(self, respx_mock):
        route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
        make_client().translate("Hi", "eng-twi", model="pra-mt", custom_terms=CustomTerms())
        assert "custom_terms" not in sent(route)

    @pytest.mark.parametrize(
        ("terms", "message"),
        [
            (CustomTerms(keep="Kofi Annan"), "keep must be a list of strings"),
            (CustomTerms(keep=["ok", 3]), "keep must be a list of strings"),  # type: ignore[list-item]
            (CustomTerms(glossary={"a": 1}), "glossary must map strings"),  # type: ignore[dict-item]
            (CustomTerms(phrases=["a"]), "phrases must map strings"),  # type: ignore[arg-type]
            ({"keep": ["x"]}, "must be a CustomTerms"),
        ],
    )
    def test_malformed_terms_are_rejected_before_sending(self, respx_mock, terms, message):
        route = respx_mock.post(TRANSLATE_URL)
        with pytest.raises(TranslationError, match=message):
            make_client().translate("Hi", "eng-twi", model="pra-mt", custom_terms=terms)
        assert not route.called

    def test_terms_are_immutable(self):
        with pytest.raises(AttributeError):
            CustomTerms().keep = ["x"]  # type: ignore[misc]
