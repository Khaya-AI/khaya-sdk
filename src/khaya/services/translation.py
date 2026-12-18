import logging
from typing import Any

import httpx

from khaya.exceptions import TranslationError
from khaya.models import TranslationResult, Usage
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


def _payload(text: str, source: str, target: str) -> dict[str, Any]:
    return {"text": text, "source_language": source, "target_language": target}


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


def _to_result(response: httpx.Response, source: str, target: str) -> TranslationResult:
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
        model=answering_model(response.headers, None),
    )


class TranslationService:
    def __init__(self, http_client: BaseApi) -> None:
        self.http_client = http_client
        self.endpoint = http_client.config.endpoints["translation"]

    @check_authentication
    def translate(
        self, text: str, language_pair: str = "en-tw", *, timeout: float | None = None
    ) -> TranslationResult:
        """Translate text from one language to another.

        Args:
            text: The text to translate.
            language_pair: Source and target language, ``"<source>-<target>"``
                (e.g. ``"eng-twi"``).
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            TranslationResult with the translated text, language codes and
            any API warnings.

        Raises:
            TranslationError: If text is empty or language_pair is not
                ``"<source>-<target>"``.
            AuthenticationError: If no API key is configured.
            APIError: On HTTP errors from the API, including an unsupported
                language pair.
        """
        source, target = _split_pair(text, language_pair)
        logger.debug("Translating %d chars (%s)", len(text), language_pair)
        response: httpx.Response = self.http_client.request(
            "POST", self.endpoint, json=_payload(text, source, target), timeout=timeout
        )
        return _to_result(response, source, target)

    @check_authentication
    async def atranslate(
        self, text: str, language_pair: str = "en-tw", *, timeout: float | None = None
    ) -> TranslationResult:
        """Async version of translate."""
        source, target = _split_pair(text, language_pair)
        logger.debug("Translating %d chars (%s)", len(text), language_pair)
        response: httpx.Response = await self.http_client.arequest(
            "POST", self.endpoint, json=_payload(text, source, target), timeout=timeout
        )
        return _to_result(response, source, target)
