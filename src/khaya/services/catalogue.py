import logging
from typing import Any, get_args

import httpx

from khaya.exceptions import APIError
from khaya.models import Language, ModelCatalogue, Service
from khaya.services.base_api import BaseApi, decode_json
from khaya.utils import check_authentication

logger = logging.getLogger(__name__)

_SERVICES: tuple[str, ...] = get_args(Service)


def _root(http_client: BaseApi, service: Service) -> str:
    if service not in _SERVICES:
        raise APIError(f"service must be one of {', '.join(_SERVICES)}; got {service!r}", 400)
    return http_client.config.roots[service]


def _model_params(model: str | None, **params: str) -> dict[str, str]:
    if model is not None:
        if not isinstance(model, str) or not model.strip():
            raise APIError("model must be a non-empty string", 400)
        params["model"] = model
    return params


def _unexpected(what: str, body: Any, response: httpx.Response) -> APIError:
    return APIError(f"Unexpected {what} response: {str(body)[:200]}", response.status_code)


def _field(response: httpx.Response, name: str) -> Any:
    body = decode_json(response)
    if not isinstance(body, dict) or name not in body:
        raise _unexpected(name, body, response)
    return body[name]


def _catalogue(response: httpx.Response) -> ModelCatalogue:
    body = decode_json(response)
    models = body.get("models") if isinstance(body, dict) else None
    default = body.get("default") if isinstance(body, dict) else None
    if not isinstance(models, list) or not isinstance(default, str | None):
        raise _unexpected("models", body, response)
    return ModelCatalogue(models=[str(m) for m in models], default=default)


def _languages(response: httpx.Response, service: Service) -> list[Language]:
    """Read the three shapes the services use into one list.

    Translation maps code to name, ASR lists ``{"code", "name"}`` objects, and
    TTS maps name to code.
    """
    raw = _field(response, "languages")
    if isinstance(raw, list):
        if not all(isinstance(e, dict) and isinstance(e.get("code"), str) for e in raw):
            raise _unexpected("languages", raw, response)
        return [Language(code=e["code"], name=str(e.get("name", e["code"]))) for e in raw]
    if isinstance(raw, dict):
        if service == "tts":
            return [Language(code=str(code), name=str(name)) for name, code in raw.items()]
        return [Language(code=str(code), name=str(name)) for code, name in raw.items()]
    raise _unexpected("languages", raw, response)


def _speakers(response: httpx.Response) -> list[str]:
    raw = _field(response, "speakers")
    if isinstance(raw, list):
        return [str(s) for s in raw]
    if isinstance(raw, dict):
        # Grouped by voice family when the API is not given a language.
        return [str(s) for group in raw.values() if isinstance(group, list) for s in group]
    raise _unexpected("speakers", raw, response)


class CatalogueService:
    """What each service offers: models, languages and voices."""

    def __init__(self, http_client: BaseApi) -> None:
        self.http_client = http_client

    @check_authentication
    def models(self, service: Service) -> ModelCatalogue:
        """List the models a service offers. See `KhayaClient.models`."""
        url = f"{_root(self.http_client, service)}/models"
        return _catalogue(self.http_client.request("GET", url))

    @check_authentication
    async def amodels(self, service: Service) -> ModelCatalogue:
        """Async version of models."""
        url = f"{_root(self.http_client, service)}/models"
        return _catalogue(await self.http_client.arequest("GET", url))

    @check_authentication
    def languages(self, service: Service, *, model: str | None = None) -> list[Language]:
        """List the languages a service, or one of its models, accepts."""
        url = f"{_root(self.http_client, service)}/languages"
        response = self.http_client.request("GET", url, params=_model_params(model))
        return _languages(response, service)

    @check_authentication
    async def alanguages(self, service: Service, *, model: str | None = None) -> list[Language]:
        """Async version of languages."""
        url = f"{_root(self.http_client, service)}/languages"
        response = await self.http_client.arequest("GET", url, params=_model_params(model))
        return _languages(response, service)

    @check_authentication
    def speakers(self, language: str, *, model: str | None = None) -> list[str]:
        """List the TTS voices for a language, and optionally a model."""
        url = f"{_root(self.http_client, 'tts')}/speakers"
        params = _model_params(model, language=language)
        return _speakers(self.http_client.request("GET", url, params=params))

    @check_authentication
    async def aspeakers(self, language: str, *, model: str | None = None) -> list[str]:
        """Async version of speakers."""
        url = f"{_root(self.http_client, 'tts')}/speakers"
        params = _model_params(model, language=language)
        return _speakers(await self.http_client.arequest("GET", url, params=params))
