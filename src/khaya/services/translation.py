import logging
from collections.abc import Mapping
from typing import Any

import httpx

from khaya.exceptions import TranslationError
from khaya.models import CustomTerms, TranslationResult, Usage
from khaya.services.base_api import BaseApi, decode_json
from khaya.services.metadata import answering_model
from khaya.utils import check_authentication

logger = logging.getLogger(__name__)


def _split_pair(text: str, language_pair: str) -> tuple[str, str]:
    """Split ``"eng-twi"`` into source and target, checking only the shape."""
    # .strip(): whitespace-only text is billed for nothing.
    if not isinstance(text, str) or not text.strip() or not language_pair:
        raise TranslationError("Text and language pair are required", 400)
    if not isinstance(language_pair, str):
        raise TranslationError("language_pair must be a string such as 'eng-twi'", 400)
    source, _, target = language_pair.partition("-")
    if not source or not target:
        raise TranslationError(
            f"language_pair must be '<source>-<target>', e.g. 'eng-twi'; got {language_pair!r}",
            400,
        )
    return source, target


def _check_model(model: str | None) -> None:
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise TranslationError("model must be a non-empty string", 400)


def _mapping(name: str, value: object) -> dict[str, str]:
    if not isinstance(value, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise TranslationError(f"custom_terms.{name} must map strings to strings", 400)
    return dict(value)


def _terms_payload(terms: CustomTerms) -> dict[str, Any]:
    """The ``custom_terms`` field, with empty lists left out."""
    if not isinstance(terms, CustomTerms):
        raise TranslationError("custom_terms must be a CustomTerms", 400)
    # A bare string would be sent one letter per term.
    if isinstance(terms.keep, str) or not all(isinstance(t, str) for t in terms.keep):
        raise TranslationError("custom_terms.keep must be a list of strings", 400)
    payload: dict[str, Any] = {
        "phrases": _mapping("phrases", terms.phrases),
        "glossary": _mapping("glossary", terms.glossary),
        "keep": list(terms.keep),
    }
    return {name: value for name, value in payload.items() if value}


def _count(terms: CustomTerms | None) -> int:
    if terms is None:
        return 0
    return len(terms.phrases) + len(terms.glossary) + len(terms.keep)


def _payload(
    text: str, source: str, target: str, model: str | None, terms: CustomTerms | None
) -> dict[str, Any]:
    _check_model(model)
    payload: dict[str, Any] = {"text": text, "source_language": source, "target_language": target}
    if model is not None:
        payload["model"] = model
    if terms is not None and (custom := _terms_payload(terms)):
        payload["custom_terms"] = custom
    return payload


def _warnings(body: dict[str, Any]) -> list[str]:
    raw = body.get("warnings")
    if not isinstance(raw, list):
        return []
    warnings = [item if isinstance(item, str) else str(item) for item in raw]
    if warnings:
        # A count only: an unreadable custom term comes back quoted in its warning.
        logger.warning(
            "The translation API returned %d advisories; see TranslationResult.warnings",
            len(warnings),
        )
    return warnings


def _to_result(
    response: httpx.Response, source: str, target: str, model: str | None
) -> TranslationResult:
    """Build a result from the ``{"text": ..., "warnings": [...]}`` body.

    A bare JSON string, which the older request format returned, is accepted too.
    """
    body = decode_json(response)
    if isinstance(body, str):
        text, warnings = body, []
    elif isinstance(body, dict) and isinstance(body.get("text"), str):
        text, warnings = body["text"], _warnings(body)
    else:
        raise TranslationError(
            f"Unexpected translation response: {str(body)[:200]}", response.status_code
        )
    return TranslationResult(
        text=text,
        source_language=source,
        target_language=target,
        usage=Usage.from_headers(response.headers),
        warnings=warnings,
        model=answering_model(response.headers, model),
    )


class TranslationService:
    def __init__(self, http_client: BaseApi) -> None:
        self.http_client = http_client
        self.endpoint = http_client.config.endpoints["translation"]

    @check_authentication
    def translate(
        self,
        text: str,
        language_pair: str = "en-tw",
        *,
        model: str | None = None,
        custom_terms: CustomTerms | None = None,
        timeout: float | None = None,
    ) -> TranslationResult:
        """Translate text from one language to another.

        Args:
            text: The text to translate.
            language_pair: Source and target language, ``"<source>-<target>"``
                (e.g. ``"eng-twi"``). With ``model="pra-mt"`` neither side
                needs to be English, e.g. ``"hau-yor"``.
            model: The model to use, e.g. ``"pra-mt"``. Omit it for the API
                default. ``client.models("translation")`` lists the choices.
            custom_terms: Wording rules for this request (best effort; see
                `CustomTerms`). Needs a model that supports them, such as
                ``"pra-mt"``; otherwise the API rejects the request with
                ``UNSUPPORTED_OPTION``.
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            TranslationResult with the translated text, language codes and
            any API warnings.

        Raises:
            TranslationError: If text is empty, language_pair is not
                ``"<source>-<target>"``, or custom_terms is malformed.
            AuthenticationError: If no API key is configured.
            APIError: On HTTP errors from the API, including an unsupported
                language pair.
        """
        source, target = _split_pair(text, language_pair)
        payload = _payload(text, source, target, model, custom_terms)
        logger.debug(
            "Translating %d chars (%s, model=%s, %d custom terms)",
            len(text),
            language_pair,
            model,
            _count(custom_terms),
        )
        response: httpx.Response = self.http_client.request(
            "POST",
            self.endpoint,
            json=payload,
            timeout=timeout,
        )
        return _to_result(response, source, target, model)

    @check_authentication
    async def atranslate(
        self,
        text: str,
        language_pair: str = "en-tw",
        *,
        model: str | None = None,
        custom_terms: CustomTerms | None = None,
        timeout: float | None = None,
    ) -> TranslationResult:
        """Async version of translate."""
        source, target = _split_pair(text, language_pair)
        payload = _payload(text, source, target, model, custom_terms)
        logger.debug(
            "Translating %d chars (%s, model=%s, %d custom terms)",
            len(text),
            language_pair,
            model,
            _count(custom_terms),
        )
        response: httpx.Response = await self.http_client.arequest(
            "POST",
            self.endpoint,
            json=payload,
            timeout=timeout,
        )
        return _to_result(response, source, target, model)
