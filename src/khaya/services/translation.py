import logging

import httpx

from khaya.exceptions import TranslationError
from khaya.models import TranslationResult, Usage
from khaya.services.base_api import BaseApi, decode_json
from khaya.services.metadata import answering_model
from khaya.utils import check_authentication

logger = logging.getLogger(__name__)


def _parse_language_pair(text: str, language_pair: str) -> tuple[str, str]:
    # .strip(): whitespace-only text is billed for nothing.
    if not isinstance(text, str) or not text.strip() or not language_pair:
        raise TranslationError("Text and language pair are required", 400)
    parts = language_pair.split("-", 1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return parts[0], ""


def _translated_text(response: httpx.Response) -> str:
    """Read the translation from either shape the API returns.

    A ``{"in", "lang"}`` request (what the SDK sends) gets a bare string; the
    newer ``{"text", "source_language", "target_language"}`` format gets
    ``{"text": ..., ...}``. Both are accepted so either request format works.
    """
    body = decode_json(response)
    if isinstance(body, str):
        return body
    if isinstance(body, dict) and isinstance(body.get("text"), str):
        return str(body["text"])
    raise TranslationError(
        f"Unexpected translation response: {str(body)[:200]}", response.status_code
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
            language_pair: The language pair (e.g. ``"en-tw"``).
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            TranslationResult with the translated text and language codes.

        Raises:
            TranslationError: If text or language_pair are empty.
            AuthenticationError: If no API key is configured.
            APIError: On HTTP errors from the API, including an unsupported
                language pair.
        """
        source, target = _parse_language_pair(text, language_pair)
        logger.debug("Translating %d chars (%s)", len(text), language_pair)
        response: httpx.Response = self.http_client.request(
            "POST", self.endpoint, json={"in": text, "lang": language_pair}, timeout=timeout
        )
        return TranslationResult(
            text=_translated_text(response),
            source_language=source,
            target_language=target,
            usage=Usage.from_headers(response.headers),
            model=answering_model(response.headers, None),
        )

    @check_authentication
    async def atranslate(
        self, text: str, language_pair: str = "en-tw", *, timeout: float | None = None
    ) -> TranslationResult:
        """Async version of translate."""
        source, target = _parse_language_pair(text, language_pair)
        logger.debug("Translating %d chars (%s)", len(text), language_pair)
        response: httpx.Response = await self.http_client.arequest(
            "POST", self.endpoint, json={"in": text, "lang": language_pair}, timeout=timeout
        )
        return TranslationResult(
            text=_translated_text(response),
            source_language=source,
            target_language=target,
            usage=Usage.from_headers(response.headers),
            model=answering_model(response.headers, None),
        )
