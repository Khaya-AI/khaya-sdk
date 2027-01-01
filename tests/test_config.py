import pytest
from pydantic import ValidationError

from khaya.config import DevSettings, Settings
from khaya.constants import RETRY_ATTEMPTS, TIMEOUT


def test_default_config(monkeypatch):
    monkeypatch.delenv("KHAYA_API_KEY", raising=False)

    config = Settings(api_key="test_api_key")

    assert config.api_key == "test_api_key"
    assert config.base_url == "https://api.khaya.ai"
    assert config.timeout == TIMEOUT
    assert config.retry_attempts == RETRY_ATTEMPTS
    assert "translation" in config.endpoints
    assert "asr" in config.endpoints
    assert "tts" in config.endpoints


def test_repr_does_not_expose_the_api_key():
    config = Settings(api_key="secret-key")
    assert "secret-key" not in repr(config)
    assert "secret-key" not in str(config)


def test_endpoints_include_base_url():
    config = Settings(api_key="key")
    assert config.endpoints["translation"].startswith(config.base_url)
    assert config.endpoints["asr"].startswith(config.base_url)
    assert config.endpoints["tts"].startswith(config.base_url)


def test_extra_fields_are_forbidden():
    with pytest.raises(ValidationError):
        Settings(api_key="key", unknown_field="oops")


def test_http_base_url_rejected():
    with pytest.raises(ValidationError, match="HTTPS"):
        Settings(api_key="key", base_url="http://translation-api.ghananlp.org")


def test_base_url_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("KHAYA_BASE_URL", "https://staging.example.com")
    endpoints = Settings(api_key="k").endpoints
    assert endpoints["translation"] == "https://staging.example.com/translate/v1/translate"


def test_custom_timeout_and_retries():
    config = Settings(api_key="key", timeout=60, retry_attempts=5)
    assert config.timeout == 60
    assert config.retry_attempts == 5


def test_zero_retry_attempts_rejected():
    # retry_attempts=0 used to skip the request entirely and then raise
    # "Request failed after retries" — describing retries that never ran.
    with pytest.raises(ValidationError):
        Settings(api_key="key", retry_attempts=0)


def test_non_positive_timeout_rejected():
    with pytest.raises(ValidationError):
        Settings(api_key="key", timeout=0)


def test_config_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("KHAYA_API_KEY", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text("KHAYA_API_KEY=from_env_file\n")

    # Deliberately no monkeypatch.setenv here: with the variable also exported,
    # the assertion passes whether or not _env_file is ever read.
    config = DevSettings(_env_file=str(env_file))
    assert config.api_key == "from_env_file"


def test_env_file_can_hold_other_variables(tmp_path, monkeypatch):
    """A project's .env is shared, so other applications' lines must not crash the SDK."""
    monkeypatch.delenv("KHAYA_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("KHAYA_API_KEY=key\nKHAYA_MODEL=other-app\nDATABASE_URL=postgres://db\n")

    assert DevSettings(_env_file=str(env_file)).api_key == "key"


def test_env_file_ignores_unprefixed_names(tmp_path, monkeypatch):
    """An unrelated BASE_URL must not redirect the API key to another host."""
    monkeypatch.delenv("KHAYA_BASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("BASE_URL=https://elsewhere.example.com\n")

    assert DevSettings(_env_file=str(env_file)).base_url == "https://api.khaya.ai"


def test_environment_wins_over_the_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("KHAYA_TIMEOUT", "60")
    env_file = tmp_path / ".env"
    env_file.write_text("KHAYA_TIMEOUT=5\nKHAYA_RETRY_ATTEMPTS=7\n")

    config = DevSettings(_env_file=str(env_file))

    assert (config.timeout, config.retry_attempts) == (60, 7)


def test_dev_settings_still_reads_dot_env_from_the_working_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("KHAYA_TIMEOUT", raising=False)
    (tmp_path / ".env").write_text("KHAYA_TIMEOUT=45\n")
    monkeypatch.chdir(tmp_path)

    assert DevSettings().timeout == 45


def test_dev_settings_still_rejects_invalid_values_and_unknown_arguments(tmp_path, monkeypatch):
    monkeypatch.delenv("KHAYA_TIMEOUT", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("KHAYA_TIMEOUT=soon\n")

    with pytest.raises(ValidationError, match="timeout"):
        DevSettings(_env_file=str(env_file))
    with pytest.raises(ValidationError, match="timout"):
        DevSettings(_env_file=None, timout=5)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


def test_default_endpoints_are_the_platform_v1_routes():
    endpoints = Settings(api_key="k").endpoints
    assert endpoints == {
        "translation": "https://api.khaya.ai/translate/v1/translate",
        "asr": "https://api.khaya.ai/asr/v1/transcribe",
        "tts": "https://api.khaya.ai/tts/v1/synthesize",
    }


def test_endpoints_follow_a_custom_base_url_without_a_double_slash():
    endpoints = Settings(api_key="k", base_url="https://staging.example.com/").endpoints
    assert endpoints["asr"] == "https://staging.example.com/asr/v1/transcribe"


@pytest.mark.parametrize("field", ["translation_version", "asr_version", "tts_version"])
def test_removed_version_options_are_rejected(field):
    """0.3.x selected per-service API versions; the platform has only v1."""
    with pytest.raises(ValidationError):
        Settings(api_key="k", **{field: "v1"})


def test_timeout_accepts_fractions_of_a_second():
    assert Settings(api_key="key", timeout=2.5).timeout == 2.5


@pytest.mark.parametrize(
    "url", ["http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000"]
)
def test_plain_http_is_allowed_for_this_machine(url):
    assert Settings(api_key="key", base_url=url).base_url == url


@pytest.mark.parametrize(
    "url", ["http://api.khaya.ai", "http://localhost.evil.example", "ftp://localhost"]
)
def test_plain_http_is_refused_for_any_other_host(url):
    with pytest.raises(ValidationError, match="HTTPS is required"):
        Settings(api_key="key", base_url=url)
