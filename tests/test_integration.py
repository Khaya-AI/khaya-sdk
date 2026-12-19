"""Integration tests — require a real KHAYA_API_KEY and network access.

Run with ``pytest -m integration``. Deselected in normal CI; run on a
schedule by .github/workflows/smoke.yml.

Loose about content (model output drifts), strict about shape — the types,
attributes, and exceptions the SDK promises.

Tests marked ``new_services`` cover the new models (pra-mt, birim-asr@2,
volta-tts). Production and staging both have them, so an environment that does
not confirm model selection fails the run. Staging can take about two minutes
to wake: set ``KHAYA_TIMEOUT=180``.
"""

import os
import struct
import wave
from pathlib import Path

import pytest

from khaya import CustomTerms, KhayaClient
from khaya.config import Settings
from khaya.constants import (
    SUPPORTED_ASR_LANGUAGES,
    SUPPORTED_LANGUAGE_PAIRS,
    SUPPORTED_TTS_LANGUAGES,
    SUPPORTED_TTS_SPEAKERS,
)
from khaya.exceptions import (
    APIError,
    ASRTranscriptionError,
    AuthenticationError,
    BadRequestError,
)
from khaya.models import SynthesisResult, TranscriptionResult, TranslationResult

AUDIO_FIXTURE = Path(__file__).parent / "me_ho_ye.wav"


def _config_like(client: KhayaClient, api_key: str) -> Settings:
    """Settings that reach the same API as ``client`` with another key."""
    return Settings(api_key=api_key, base_url=client.config.base_url, retry_attempts=1)


@pytest.fixture(scope="session")
def integration_client():
    api_key = os.environ.get("KHAYA_API_KEY")
    if not api_key:
        pytest.skip("KHAYA_API_KEY environment variable not set")
    # The suite outpaces the key's per-minute limit, and 429s carry no
    # Retry-After. Seven attempts back off ~63s, past one rate-limit window.
    with KhayaClient(config=Settings(api_key=api_key, retry_attempts=7)) as client:
        _warm_up(client)
        yield client


# Long enough for a cold staging service to wake.
_WARM_UP_TIMEOUT = 300


def _warm_up(client: KhayaClient) -> None:
    """Wake each service once, so the first test does not time out on a cold start."""
    for root in client.config.roots.values():
        client.http_client.request("GET", f"{root}/languages", timeout=_WARM_UP_TIMEOUT)
    client.translate("Good morning", "eng-twi", timeout=_WARM_UP_TIMEOUT)


# Added to ASR by birim-asr version 2.
NEW_ASR_LANGUAGES = frozenset({"lin", "lug", "ful", "kpo"})


@pytest.fixture(scope="session")
def new_services(integration_client):
    """The client, once the environment confirms model selection.

    The gateway confirms a requested model in X-Model; an older one drops the
    option silently, which would make every test below pass for the wrong
    reason. So a missing X-Model fails the run rather than skipping it.
    """
    model = integration_client.translate("Hello", "eng-twi", model="pra-mt").model
    if model is None:
        pytest.fail("The API did not confirm model='pra-mt' (no X-Model): no new models here")
    return integration_client


# ---------------------------------------------------------------------------
# Translation
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_translate_en_to_tw(integration_client):
    result = integration_client.translate("Good morning", "en-tw")
    assert isinstance(result, TranslationResult)
    assert isinstance(result.text, str) and result.text.strip()
    assert result.source_language == "en"
    assert result.target_language == "tw"


@pytest.mark.integration
@pytest.mark.parametrize("pair", ["en-tw", "en-twi", "eng-twi"])
def test_api_accepts_multiple_code_spellings(integration_client, pair):
    """Justifies removing client-side validation: fails if the API narrows."""
    result = integration_client.translate("Good morning", pair)
    assert result.text.strip()


@pytest.mark.integration
def test_unsupported_pair_returns_structured_error(integration_client):
    with pytest.raises(APIError) as exc:
        integration_client.translate("Hello", "en-zz")
    assert exc.value.status_code == 400
    assert exc.value.code == "VALIDATION_FAILED"
    targets = {d.get("target") for d in exc.value.details}
    assert targets & {"language_pair", "source_language", "target_language"}


@pytest.mark.integration
def test_invalid_key_raises_authentication_error(integration_client):
    with KhayaClient("0" * 32, config=_config_like(integration_client, "0" * 32)) as client:
        with pytest.raises(AuthenticationError) as exc:
            client.translate("Hello", "en-tw")
    assert exc.value.status_code == 401
    assert exc.value.code == "INVALID_API_KEY"


# ---------------------------------------------------------------------------
# ASR
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_transcribe_twi(integration_client):
    result = integration_client.transcribe(str(AUDIO_FIXTURE), "tw")
    assert isinstance(result, TranscriptionResult)
    assert isinstance(result.text, str) and result.text.strip()
    assert result.language == "tw"


@pytest.mark.integration
def test_legacy_language_code_surfaces_an_api_warning(integration_client):
    """v3 advises when a legacy code is used; v1 could not carry the advisory."""
    result = integration_client.transcribe(str(AUDIO_FIXTURE), "tw")
    assert result.text.strip()
    assert any("legacy" in w.lower() for w in result.warnings)


@pytest.mark.integration
def test_iso_language_code_produces_no_warning(integration_client):
    result = integration_client.transcribe(str(AUDIO_FIXTURE), "twi")
    assert result.warnings == []


@pytest.mark.integration
@pytest.mark.parametrize("granularity", ["word", "segment"])
def test_timestamps_return_alignment_data(integration_client, granularity):
    result = integration_client.transcribe(str(AUDIO_FIXTURE), "twi", timestamps=granularity)
    assert result.timings is not None
    assert result.timings.granularity == granularity
    assert result.timings.unit == "seconds"
    entries = result.timings.words if granularity == "word" else result.timings.segments
    assert entries, f"no {granularity} timings returned"
    assert entries[0].start >= 0.0
    assert entries[-1].end > entries[0].start


@pytest.mark.integration
def test_no_timings_unless_requested(integration_client):
    assert integration_client.transcribe(str(AUDIO_FIXTURE), "twi").timings is None


# ---------------------------------------------------------------------------
# TTS
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_synthesize_twi(integration_client):
    result = integration_client.synthesize("Me ho yɛ", "twi")
    assert isinstance(result, SynthesisResult)
    assert isinstance(result.audio, bytes)
    assert len(result.audio) > 0
    assert result.language == "twi"


@pytest.mark.integration
def test_synthesized_audio_can_be_saved(integration_client, tmp_path):
    result = integration_client.synthesize("Me ho yɛ", "twi")
    out = tmp_path / "output.wav"
    result.save(str(out))
    assert out.stat().st_size == len(result.audio) > 0
    # A size assertion alone passes for a saved HTML error page.
    assert out.read_bytes()[:4] == b"RIFF"


@pytest.mark.integration
@pytest.mark.parametrize("speaker", sorted(SUPPORTED_TTS_SPEAKERS))
def test_every_documented_speaker_synthesizes(integration_client, speaker):
    result = integration_client.synthesize("Me ho yɛ", "twi", speaker=speaker)
    assert result.audio[:4] == b"RIFF"


@pytest.mark.integration
def test_speaker_reaches_the_api_under_the_field_it_reads(integration_client):
    """The wire field is speaker_id; "speaker" is silently ignored.

    Sending the wrong key produced no error and no voice change, so nothing
    caught it. This asserts the API validates what we send — which it only
    does for the field it actually reads.
    """
    with pytest.raises(APIError) as exc:
        integration_client.tts.http_client.request(
            "POST",
            integration_client.config.endpoints["tts"],
            json={"text": "Me ho yɛ", "language": "twi", "speaker_id": "not_a_speaker"},
        )
    assert exc.value.code == "VALIDATION_FAILED"
    assert any(d.get("target") == "speaker_id" for d in exc.value.details)


@pytest.mark.integration
def test_unknown_speaker_is_rejected_by_the_api(integration_client):
    with pytest.raises(BadRequestError) as exc:
        integration_client.synthesize("Me ho yɛ", "twi", speaker="robot")
    assert any(d.get("target") == "speaker_id" for d in exc.value.details)


# ---------------------------------------------------------------------------
# Routes — a wrong path is a 404, not a type error, so unit tests cannot cover it.
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_translate_route_works(integration_client):
    assert integration_client.translate("Good morning", "eng-twi").text.strip()


@pytest.mark.integration
def test_asr_route_works(integration_client):
    assert integration_client.transcribe(str(AUDIO_FIXTURE), "twi").text.strip()


@pytest.mark.integration
def test_tts_route_works(integration_client):
    assert integration_client.synthesize("Me ho yɛ", "twi").audio[:4] == b"RIFF"


# ---------------------------------------------------------------------------
# Reference data — pinned to the live catalogues so drift fails the smoke run.
# ---------------------------------------------------------------------------


def _catalogue(client, path):
    response = client.http_client.request("GET", f"{client.config.base_url}{path}")
    return response.json()["languages"]


@pytest.mark.integration
def test_translation_pairs_match_the_live_catalogue(integration_client):
    live = {language.code for language in integration_client.languages("translation")}
    assert live == {code for pair in SUPPORTED_LANGUAGE_PAIRS for code in pair.split("-")}


@pytest.mark.integration
@pytest.mark.parametrize(
    "pair", sorted(p for p in SUPPORTED_LANGUAGE_PAIRS if p.startswith("eng-"))
)
def test_listed_pairs_are_current_codes(integration_client, pair):
    """The listed codes must not be ones the API flags as deprecated."""
    result = integration_client.translate("Good morning", pair)
    assert result.text.strip()
    assert result.warnings == []


@pytest.mark.integration
def test_asr_language_list_matches_the_live_catalogue(integration_client):
    live = {entry["code"] for entry in _catalogue(integration_client, "/asr/v1/languages")}
    assert SUPPORTED_ASR_LANGUAGES == live


@pytest.mark.integration
def test_tts_language_list_matches_the_live_catalogue(integration_client):
    live = set(_catalogue(integration_client, "/tts/v1/languages").values())
    assert SUPPORTED_TTS_LANGUAGES == live


@pytest.mark.integration
def test_speaker_list_matches_the_live_catalogue(integration_client):
    # The default model's voices for one language.
    assert set(integration_client.speakers("twi")) == SUPPORTED_TTS_SPEAKERS


# ---------------------------------------------------------------------------
# Async surface
# ---------------------------------------------------------------------------


@pytest.mark.integration
async def test_async_translate(integration_client):
    result = await integration_client.atranslate("Good morning", "en-tw")
    assert isinstance(result, TranslationResult)
    assert result.text.strip()


# ---------------------------------------------------------------------------
# New services: pra-mt, birim-asr and volta-tts (handoff section 11)
# ---------------------------------------------------------------------------

# A wording the model would not produce itself, so a match proves the phrase applied.
PHRASE = CustomTerms(phrases={"Good morning.": "Mema wo akye, nua."})


def _codes(exc: pytest.ExceptionInfo[BadRequestError]) -> list[str]:
    return exc.value.detail_codes


@pytest.mark.integration
@pytest.mark.new_services
class TestNewTranslation:
    def test_pra_mt_applies_a_phrase(self, new_services):
        result = new_services.translate(
            "Good morning.", "eng-twi", model="pra-mt", custom_terms=PHRASE
        )
        assert result.text == "Mema wo akye, nua."
        assert result.model is not None and result.model.startswith("pra-mt")
        assert result.warnings == []

    async def test_async_pra_mt_applies_a_phrase(self, new_services):
        result = await new_services.atranslate(
            "Good morning.", "eng-twi", model="pra-mt", custom_terms=PHRASE
        )
        assert result.text == "Mema wo akye, nua."

    def test_phrase_keeps_the_source_punctuation(self, new_services):
        terms = CustomTerms(phrases={"Good morning.": "Mema wo akye, nua!"})
        result = new_services.translate(
            "Good morning.", "eng-twi", model="pra-mt", custom_terms=terms
        )
        assert result.text == "Mema wo akye, nua."

    def test_glossary_and_keep_are_accepted(self, new_services):
        # Best effort: the model may ignore them, so only acceptance is checked.
        terms = CustomTerms(glossary={"pineapple": "aborɔbɛ"}, keep=["Kofi Annan"])
        result = new_services.translate(
            "Kofi Annan sells pineapple.", "eng-twi", model="pra-mt", custom_terms=terms
        )
        assert result.text.strip()

    def test_custom_terms_need_a_model(self, new_services):
        with pytest.raises(BadRequestError) as exc:
            new_services.translate("Good morning.", "eng-twi", custom_terms=PHRASE)
        assert "UNSUPPORTED_OPTION" in _codes(exc)

    def test_direct_pair_without_english(self, new_services):
        assert new_services.translate("Ina kwana?", "hau-yor", model="pra-mt").text.strip()

    def test_direct_pair_needs_pra_mt(self, new_services):
        with pytest.raises(BadRequestError) as exc:
            new_services.translate("Ina kwana?", "hau-yor")
        assert "UNSUPPORTED_LANGUAGE_PAIR" in _codes(exc)

    def test_legacy_codes_add_a_warning(self, new_services):
        assert new_services.translate("Good morning", "en-tw").warnings

    def test_unknown_model(self, new_services):
        with pytest.raises(BadRequestError) as exc:
            new_services.translate("Hello", "eng-twi", model="no-such-model")
        assert "UNSUPPORTED_MODEL" in _codes(exc)


@pytest.mark.integration
@pytest.mark.new_services
class TestNewAsr:
    def test_key_terms_and_model(self, new_services):
        result = new_services.transcribe(
            str(AUDIO_FIXTURE), "twi", model="birim-asr", key_terms=["Kasapreko", "Fan Milk"]
        )
        assert result.text.strip()
        assert result.model is not None and result.model.startswith("birim-asr")

    def test_too_many_key_terms_never_reach_the_gateway(self, new_services):
        with pytest.raises(ASRTranscriptionError, match="At most 100"):
            new_services.transcribe(
                str(AUDIO_FIXTURE), "twi", key_terms=[f"t{i}" for i in range(101)]
            )

    @pytest.mark.parametrize("language", sorted(NEW_ASR_LANGUAGES))
    def test_new_languages_are_accepted(self, new_services, language):
        # Twi audio, so this checks the code is accepted, not the quality.
        assert isinstance(new_services.transcribe(str(AUDIO_FIXTURE), language).text, str)


def _is_mp3(data: bytes) -> bool:
    return data.startswith(b"ID3") or (data[0] == 0xFF and data[1] & 0xE0 == 0xE0)


@pytest.mark.integration
@pytest.mark.new_services
class TestNewTts:
    def test_female_high_on_volta_tts(self, new_services):
        result = new_services.synthesize("Me ho yɛ", "twi", "female_high", model="volta-tts")
        assert result.audio[:4] == b"RIFF"
        assert result.model is not None and result.model.startswith("volta-tts")

    def test_female_high_is_not_a_multi_voice(self, new_services):
        with pytest.raises(BadRequestError) as exc:
            new_services.synthesize("Me ho yɛ", "twi", "female_high")
        assert "INVALID_SPEAKER" in _codes(exc)

    def test_tone_marks(self, new_services):
        result = new_services.synthesize(
            "Pàpá nó rèkɔ́ { office } no", "twi", model="volta-tts", tone_marks=True
        )
        assert result.audio[:4] == b"RIFF"

    def test_tone_marks_need_volta_tts(self, new_services):
        with pytest.raises(BadRequestError) as exc:
            new_services.synthesize("Pàpá", "twi", tone_marks=True)
        assert "TONE_MARKS_UNSUPPORTED" in _codes(exc)

    def test_unknown_model(self, new_services):
        with pytest.raises(BadRequestError) as exc:
            new_services.synthesize("Me ho yɛ", "twi", model="no-such-model")
        assert "UNSUPPORTED_MODEL" in _codes(exc)

    def test_mp3_saves(self, new_services, tmp_path):
        result = new_services.synthesize("Me ho yɛ", "twi", model="volta-tts", audio_format="mp3")
        assert result.audio_format == "mp3"
        out = tmp_path / "out.mp3"
        result.save(str(out))
        assert _is_mp3(out.read_bytes())

    def test_ogg_saves(self, new_services, tmp_path):
        result = new_services.synthesize("Me ho yɛ", "twi", audio_format="ogg")
        assert result.audio_format == "ogg"
        out = tmp_path / "out.ogg"
        result.save(str(out))
        assert out.read_bytes()[:4] == b"OggS"

    def test_streamed_wav_plays_once_saved(self, new_services, tmp_path):
        out = tmp_path / "streamed.wav"
        with new_services.synthesize_stream(
            "Akwaaba. Wo ho te sɛn?", "twi", model="volta-tts"
        ) as stream:
            assert stream.audio_format == "wav"
            stream.save(str(out))
        data = out.read_bytes()
        assert struct.unpack("<I", data[4:8])[0] == len(data) - 8
        with wave.open(str(out)) as audio:  # 16-bit PCM when streamed
            assert audio.getnframes() > 0

    async def test_async_streamed_mp3(self, new_services):
        async with new_services.asynthesize_stream(
            "Akwaaba.", "twi", model="volta-tts", audio_format="mp3"
        ) as stream:
            audio = b"".join([chunk async for chunk in stream])
        assert _is_mp3(audio)


@pytest.mark.integration
@pytest.mark.new_services
class TestDiscovery:
    @pytest.mark.parametrize(
        ("service", "model"),
        [("translation", "pra-mt"), ("asr", "birim-asr"), ("tts", "volta-tts")],
    )
    def test_models(self, new_services, service, model):
        assert model in new_services.models(service).models

    def test_pra_mt_languages(self, new_services):
        codes = {
            language.code for language in new_services.languages("translation", model="pra-mt")
        }
        assert {"hau", "yor", "twi"} <= codes

    def test_new_asr_languages_are_listed(self, new_services):
        codes = {language.code for language in new_services.languages("asr")}
        assert NEW_ASR_LANGUAGES <= codes

    def test_volta_tts_voices(self, new_services):
        assert "female_high" in new_services.speakers("twi", model="volta-tts")
