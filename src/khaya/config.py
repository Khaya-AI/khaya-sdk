from typing import Any

import httpx
from pydantic import Field, field_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from khaya.constants import RETRY_ATTEMPTS, TIMEOUT

# Root of each service on the Khaya platform. The platform publishes a single
# API version, ``v1``, for every service, so there is nothing to select.
API_ROOTS: dict[str, str] = {
    "translation": "/translate/v1",
    "asr": "/asr/v1",
    "tts": "/tts/v1",
}

# The route that does each service's work.
API_ENDPOINTS: dict[str, str] = {
    "translation": f"{API_ROOTS['translation']}/translate",
    "asr": f"{API_ROOTS['asr']}/transcribe",
    "tts": f"{API_ROOTS['tts']}/synthesize",
}


_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class Settings(BaseSettings):
    """Runtime configuration for `KhayaClient`.

    Each field also reads a ``KHAYA_``-prefixed environment variable
    (``KHAYA_API_KEY``, ``KHAYA_BASE_URL``, ...).

    Attributes:
        api_key: Sent as an ``Authorization: Bearer`` token.
        base_url: API root. Must be HTTPS, except for a server on this
            machine (``http://localhost``), for local mocks.
        timeout: Default per-request timeout in seconds. Each client method
            also takes a ``timeout`` for one call.
        retry_attempts: Total attempts per request, including the first.
    """

    # repr=False keeps the key out of logs and tracebacks that print Settings.
    api_key: str | None = Field(default=None, repr=False)
    base_url: str = "https://api.khaya.ai"
    timeout: float = Field(default=TIMEOUT, gt=0)
    # retry_attempts=0 would skip the request entirely.
    retry_attempts: int = Field(default=RETRY_ATTEMPTS, ge=1)
    # Prefixed, so a BASE_URL set for an unrelated app cannot redirect the
    # API key to another host.
    model_config = SettingsConfigDict(env_file=None, extra="forbid", env_prefix="KHAYA_")

    @field_validator("base_url")
    @classmethod
    def base_url_must_use_https(cls, v: str) -> str:
        # Plain HTTP would send the API key in the clear, so it is allowed
        # only where the request never leaves this machine.
        local = v.startswith("http://") and httpx.URL(v).host in _LOOPBACK_HOSTS
        if v.startswith("https://") or local:
            return v
        raise ValueError("HTTPS is required for base_url (http is allowed for localhost only)")

    @property
    def endpoints(self) -> dict[str, str]:
        """Resolve each service to its full URL."""
        base_url = self.base_url.rstrip("/")
        return {service: f"{base_url}{path}" for service, path in API_ENDPOINTS.items()}

    @property
    def roots(self) -> dict[str, str]:
        """Resolve each service to the full URL of its root, e.g. ``.../asr/v1``."""
        base_url = self.base_url.rstrip("/")
        return {service: f"{base_url}{path}" for service, path in API_ROOTS.items()}


class _SharedDotEnvSource(DotEnvSettingsSource):
    """Reads ``.env`` the way the environment is read: only the SDK's own variables.

    The base class treats every other line as an extra field, which
    ``extra="forbid"`` rejects, and older releases also accept unprefixed names
    such as ``BASE_URL``. ``dotenv_filtering`` needs pydantic-settings 2.14.
    """

    def __call__(self) -> dict[str, Any]:
        return EnvSettingsSource.__call__(self)


class DevSettings(Settings):
    """`Settings` that also reads a local ``.env`` file.

    The file can hold other applications' variables; they are ignored.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="forbid", env_prefix="KHAYA_")

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        assert isinstance(dotenv_settings, DotEnvSettingsSource)
        shared = _SharedDotEnvSource(
            settings_cls,
            env_file=dotenv_settings.env_file,
            env_file_encoding=dotenv_settings.env_file_encoding,
        )
        return init_settings, env_settings, shared, file_secret_settings
