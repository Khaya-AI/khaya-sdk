"""Tests for the MCP server.

The tool schemas are the contract a calling model sees, so a signature change
that silently alters them is a breaking change to every client. These pin it.
"""

import json

import httpx
import pytest

pytest.importorskip("mcp", reason="requires the [mcp] extra")

from khaya import KhayaClient  # noqa: E402
from khaya.config import Settings  # noqa: E402
from khaya.mcp.server import MissingAPIKeyError, build_server  # noqa: E402

BASE_URL = "https://api.khaya.ai"
TRANSLATE_URL = f"{BASE_URL}/translate/v1/translate"
ASR_URL = f"{BASE_URL}/asr/v1/transcribe"
TTS_URL = f"{BASE_URL}/tts/v1/synthesize"
WAV_BYTES = b"RIFF$\x00\x00\x00WAVEfmt " + b"\x00" * 24
AUDIO_HEADERS = {"content-type": "audio/wav"}


@pytest.fixture
def server():
    config = Settings(api_key="test-api-key", retry_attempts=1)
    return build_server(KhayaClient(api_key="test-api-key", config=config))


# ---------------------------------------------------------------------------
# Tool contract
# ---------------------------------------------------------------------------


async def test_expected_tools_are_registered(server):
    names = {t.name for t in await server.list_tools()}
    assert names == {
        "translate",
        "transcribe",
        "synthesize",
        "list_languages",
        "list_models",
        "list_speakers",
    }


async def test_every_tool_has_a_description(server):
    """The description is the only documentation the model gets."""
    for tool in await server.list_tools():
        assert tool.description and len(tool.description) > 40, tool.name


@pytest.mark.parametrize(
    ("tool_name", "required"),
    [
        ("translate", ["text"]),
        ("transcribe", ["audio_path"]),
        ("synthesize", ["text", "output_path"]),
        ("list_languages", ["service"]),
        ("list_models", ["service"]),
        ("list_speakers", ["language"]),
    ],
)
async def test_required_arguments(server, tool_name, required):
    tool = next(t for t in await server.list_tools() if t.name == tool_name)
    assert tool.input_schema.get("required", []) == required


async def test_enum_arguments_are_constrained(server):
    """A model should not be able to invent a granularity or a service."""
    tools = {t.name: t for t in await server.list_tools()}

    timestamps = tools["transcribe"].input_schema["properties"]["timestamps"]
    assert {"word", "segment"} == set(timestamps["anyOf"][0]["enum"])

    service = tools["list_languages"].input_schema["properties"]["service"]
    assert set(service["enum"]) == {"translation", "asr", "tts"}

    audio_format = tools["synthesize"].input_schema["properties"]["audio_format"]
    assert {"wav", "mp3", "ogg"} == set(audio_format["anyOf"][0]["enum"])


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


async def test_translate_returns_text(server, respx_mock):
    respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="Mema wo akwaaba"))
    result = await server.call_tool("translate", {"text": "Good morning"})
    assert result.structured_content == {
        "text": "Mema wo akwaaba",
        "warnings": [],
        "model": None,
    }


async def test_translate_defaults_to_iso_codes(server, respx_mock):
    route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
    await server.call_tool("translate", {"text": "Good morning"})
    body = json.loads(route.calls.last.request.content)
    assert (body["source_language"], body["target_language"]) == ("eng", "twi")


async def test_transcribe_surfaces_warnings_and_timings(server, respx_mock, tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(WAV_BYTES)
    respx_mock.post(ASR_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "text": "Me ho yɛ.",
                "warnings": ["'tw' is a legacy code."],
                "timings": {
                    "unit": "seconds",
                    "granularity": "word",
                    "segments": [],
                    "words": [{"word": "Me", "start": 0.0, "end": 0.12}],
                },
            },
        )
    )
    result = await server.call_tool(
        "transcribe", {"audio_path": str(audio), "language": "tw", "timestamps": "word"}
    )
    content = result.structured_content
    assert content["text"] == "Me ho yɛ."
    assert content["warnings"] == ["'tw' is a legacy code."]
    assert content["timings"]["words"][0]["word"] == "Me"


async def test_transcribe_omits_timings_when_not_requested(server, respx_mock, tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(WAV_BYTES)
    respx_mock.post(ASR_URL).mock(return_value=httpx.Response(200, json={"text": "hi"}))
    result = await server.call_tool("transcribe", {"audio_path": str(audio)})
    assert result.structured_content["timings"] is None


async def test_synthesize_writes_a_file_and_returns_its_path(server, respx_mock, tmp_path):
    respx_mock.post(TTS_URL).mock(
        return_value=httpx.Response(200, content=WAV_BYTES, headers=AUDIO_HEADERS)
    )
    out = tmp_path / "out.wav"
    result = await server.call_tool(
        "synthesize", {"text": "Me ho yɛ", "output_path": str(out), "language": "twi"}
    )
    assert result.structured_content == {"path": str(out), "audio_format": "wav", "model": None}
    assert out.read_bytes() == WAV_BYTES


async def test_list_languages_uses_bundled_constants_without_network(server):
    from khaya.constants import SUPPORTED_TTS_LANGUAGES

    result = await server.call_tool("list_languages", {"service": "tts"})
    assert set(result.structured_content["codes"]) == set(SUPPORTED_TTS_LANGUAGES)


async def test_list_languages_refresh_reads_the_live_catalogue(server, respx_mock):
    respx_mock.get(f"{BASE_URL}/asr/v1/languages").mock(
        return_value=httpx.Response(200, json={"languages": [{"code": "twi", "name": "Twi"}]})
    )
    result = await server.call_tool("list_languages", {"service": "asr", "refresh": True})
    assert result.structured_content["codes"] == ["twi"]


async def test_translate_passes_model_and_custom_terms(server, respx_mock):
    route = respx_mock.post(TRANSLATE_URL).mock(
        return_value=httpx.Response(
            200, json={"text": "x", "warnings": []}, headers={"X-Model": "pra-mt@1"}
        )
    )
    result = await server.call_tool(
        "translate",
        {
            "text": "Good morning.",
            "language_pair": "hau-yor",
            "model": "pra-mt",
            "phrases": {"Good morning.": "Maakye!"},
            "keep": ["Kofi Annan"],
        },
    )
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == "pra-mt"
    assert body["custom_terms"] == {"phrases": {"Good morning.": "Maakye!"}, "keep": ["Kofi Annan"]}
    assert result.structured_content["model"] == "pra-mt@1"


async def test_translate_without_terms_sends_none(server, respx_mock):
    route = respx_mock.post(TRANSLATE_URL).mock(return_value=httpx.Response(200, json="x"))
    await server.call_tool("translate", {"text": "Hi", "glossary": {}})
    assert "custom_terms" not in json.loads(route.calls.last.request.content)


async def test_transcribe_passes_model_and_key_terms(server, respx_mock, tmp_path):
    audio = tmp_path / "a.wav"
    audio.write_bytes(WAV_BYTES)
    route = respx_mock.post(ASR_URL).mock(
        return_value=httpx.Response(200, json={"text": "hi", "model": "birim-asr@2"})
    )
    result = await server.call_tool(
        "transcribe",
        {"audio_path": str(audio), "model": "birim-asr", "key_terms": ["Melcom", "Fan Milk"]},
    )
    assert route.calls.last.request.url.params.get_list("terms") == ["Melcom", "Fan Milk"]
    assert result.structured_content["model"] == "birim-asr@2"


async def test_synthesize_passes_the_new_options(server, respx_mock, tmp_path):
    route = respx_mock.post(TTS_URL).mock(
        return_value=httpx.Response(
            200, content=b"ID3", headers={"content-type": "audio/mp3", "X-Model": "volta-tts@1"}
        )
    )
    out = tmp_path / "out.mp3"
    result = await server.call_tool(
        "synthesize",
        {
            "text": "Pàpá",
            "output_path": str(out),
            "speaker": "female_high",
            "model": "volta-tts",
            "audio_format": "mp3",
            "tone_marks": True,
        },
    )
    body = json.loads(route.calls.last.request.content)
    assert (body["format"], body["tone_marks"], body["speaker_id"]) == ("mp3", True, "female_high")
    assert result.structured_content == {
        "path": str(out),
        "audio_format": "mp3",
        "model": "volta-tts@1",
    }


async def test_list_languages_for_a_model_is_live(server, respx_mock):
    route = respx_mock.get(f"{BASE_URL}/translate/v1/languages").mock(
        return_value=httpx.Response(200, json={"languages": {"yor": "Yoruba", "hau": "Hausa"}})
    )
    result = await server.call_tool("list_languages", {"service": "translation", "model": "pra-mt"})
    assert result.structured_content == {
        "service": "translation",
        "model": "pra-mt",
        "codes": ["hau", "yor"],
    }
    assert route.calls.last.request.url.params["model"] == "pra-mt"


async def test_translation_refresh_keeps_the_bundled_pairs(server):
    from khaya.constants import SUPPORTED_LANGUAGE_PAIRS

    result = await server.call_tool("list_languages", {"service": "translation", "refresh": True})
    assert set(result.structured_content["codes"]) == set(SUPPORTED_LANGUAGE_PAIRS)


async def test_list_models(server, respx_mock):
    respx_mock.get(f"{BASE_URL}/tts/v1/models").mock(
        return_value=httpx.Response(
            200, json={"models": ["multi", "volta-tts"], "default": "multi"}
        )
    )
    result = await server.call_tool("list_models", {"service": "tts"})
    assert result.structured_content == {
        "service": "tts",
        "models": ["multi", "volta-tts"],
        "default": "multi",
    }


async def test_list_speakers(server, respx_mock):
    respx_mock.get(f"{BASE_URL}/tts/v1/speakers").mock(
        return_value=httpx.Response(200, json={"speakers": ["female", "female_high"]})
    )
    result = await server.call_tool("list_speakers", {"language": "twi", "model": "volta-tts"})
    assert result.structured_content["speakers"] == ["female", "female_high"]


async def test_descriptions_set_expectations(server):
    """The model must know what is best effort and what may be missing."""
    tools = {t.name: " ".join((t.description or "").split()) for t in await server.list_tools()}
    assert "best effort" in tools["translate"]
    assert "Every pair goes through English" not in tools["translate"]
    assert "hints, not guarantees" in tools["transcribe"]
    assert "list_speakers" in tools["synthesize"]


async def test_instructions_explain_opting_in(server):
    instructions = " ".join((server.instructions or "").split())
    assert "opt-in" in instructions
    assert "list_models" in instructions


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


async def test_sdk_errors_reach_the_model_as_actionable_text(server, tmp_path, respx_mock):
    """MCP converts a raised exception into is_error plus the message.

    The message must name the valid options so the model can retry correctly.
    """
    from mcp.server.mcpserver.exceptions import ToolError

    body = {
        "detail": {
            "error": "VALIDATION_FAILED",
            "message": "The request payload contains invalid parameters.",
            "details": [
                {
                    "code": "INVALID_SPEAKER",
                    "message": "Valid voices: female, male_high, male_low",
                    "target": "speaker_id",
                }
            ],
        }
    }
    respx_mock.post(TTS_URL).mock(return_value=httpx.Response(400, json=body))
    # mcp 2.1+ hides the message of any exception that is not a ToolError, so
    # this fails if the server stops translating SDK errors.
    with pytest.raises(ToolError, match="male_high"):
        await server.call_tool(
            "synthesize",
            {"text": "hi", "output_path": str(tmp_path / "x.wav"), "speaker": "robot"},
        )


async def test_api_errors_keep_their_message_and_request_id(server, tmp_path, respx_mock):
    from mcp.server.mcpserver.exceptions import ToolError

    respx_mock.post(TRANSLATE_URL).mock(
        return_value=httpx.Response(
            402,
            json={"detail": {"error": "INSUFFICIENT_CREDITS", "balance": 1, "request_id": "r-9"}},
        )
    )
    with pytest.raises(ToolError, match="INSUFFICIENT_CREDITS") as exc:
        await server.call_tool("translate", {"text": "hi"})
    assert "r-9" in str(exc.value)


def test_missing_api_key_fails_at_construction(monkeypatch):
    monkeypatch.delenv("KHAYA_API_KEY", raising=False)
    with pytest.raises(MissingAPIKeyError, match="KHAYA_API_KEY"):
        build_server()


def test_lazy_export_keeps_the_package_importable_without_mcp():
    """khaya.mcp must import even when the extra is absent.

    The console script goes through khaya.mcp.__main__, which triggers this
    package's __init__. An eager import of the server here would raise before
    main() could print the install hint.
    """
    import ast
    from pathlib import Path

    source = Path("src/khaya/mcp/__init__.py").read_text()
    tree = ast.parse(source)
    top_level_imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    imported = {
        alias.name
        for node in top_level_imports
        for alias in node.names
        if isinstance(node, ast.Import)
    } | {node.module for node in top_level_imports if isinstance(node, ast.ImportFrom)}
    assert not any(m and m.startswith(("mcp", "khaya.mcp.server")) for m in imported)


def test_build_server_is_still_reachable_from_the_package():
    from khaya.mcp import build_server as lazy

    assert lazy is build_server


def test_console_script_keeps_request_urls_out_of_the_logs(monkeypatch):
    """An ASR URL carries the key terms, which httpx would log at INFO."""
    import logging

    import khaya.mcp.__main__ as entry
    import khaya.mcp.server as server_module

    class Server:
        def run(self, transport: str) -> None:
            self.transport = transport

    monkeypatch.setattr(server_module, "build_server", lambda: Server())
    httpx_logger = logging.getLogger("httpx")
    monkeypatch.setattr(httpx_logger, "level", logging.NOTSET)
    entry.main()
    assert httpx_logger.level == logging.WARNING
