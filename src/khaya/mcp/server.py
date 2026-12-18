"""Tool definitions for the Khaya MCP server.

Tool docstrings are the only documentation the calling model sees, so they
carry the guidance a human would get from the docs — especially which language
codes are valid, since guessing between ``tw``, ``twi`` and ``eng-twi`` is the
most likely way a model gets this wrong.
"""

import functools
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any, Literal, ParamSpec, TypeVar

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from khaya import CustomTerms, KhayaClient, __version__
from khaya.constants import (
    SUPPORTED_ASR_LANGUAGES,
    SUPPORTED_LANGUAGE_PAIRS,
    SUPPORTED_TTS_LANGUAGES,
)
from khaya.exceptions import APIError, AuthenticationError

Service = Literal["translation", "asr", "tts"]
Granularity = Literal["word", "segment"]
AudioFormat = Literal["wav", "mp3", "ogg"]

INSTRUCTIONS = """Translation, speech recognition and text-to-speech for 30+ African
languages via the Khaya API.

Language codes are ISO 639-3 (three letters): twi, ewe, gaa, yor, hau, swa.
Older two-letter codes (tw, ee, yo) still work but are deprecated. Call
list_languages when unsure — do not guess.

Each service has newer models (pra-mt, birim-asr, volta-tts) that add
features. Call list_models to see what the API offers. The newer models are
not on production yet: where they are missing, the API may ignore the model
and its options, and the result's "model" is null."""

_NEW_SERVICES = (
    "The newer models are not on production yet: if the result's model is "
    "null, the API did not confirm the model and may have ignored its options."
)

_CATALOGUES: dict[str, frozenset[str]] = {
    "translation": SUPPORTED_LANGUAGE_PAIRS,
    "asr": SUPPORTED_ASR_LANGUAGES,
    "tts": SUPPORTED_TTS_LANGUAGES,
}


class MissingAPIKeyError(RuntimeError):
    """Raised at startup rather than on the first tool call."""


_P = ParamSpec("_P")
_R = TypeVar("_R")


def _report_sdk_errors(fn: Callable[_P, Awaitable[_R]]) -> Callable[_P, Awaitable[_R]]:
    """Surface SDK errors to the model as ``ToolError``.

    From mcp 2.1 a tool failure other than ``ToolError`` is treated as a crash,
    and the model sees only ``Error executing tool <name>``. An SDK error is an
    anticipated failure whose message tells the model how to recover (valid
    speakers, a top-up link, the request ID), so it is passed on in full.
    """

    @functools.wraps(fn)
    async def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        try:
            return await fn(*args, **kwargs)
        except APIError as e:
            raise ToolError(str(e)) from e

    return wrapper


def _client() -> KhayaClient:
    api_key = os.environ.get("KHAYA_API_KEY")
    if not api_key:
        raise MissingAPIKeyError(
            "KHAYA_API_KEY is not set. Add it to the env block of your MCP "
            "client configuration for this server."
        )
    return KhayaClient(api_key)


def build_server(client: KhayaClient | None = None) -> MCPServer:
    """Construct the server with its tools registered.

    Args:
        client: Injected for tests. Built from ``KHAYA_API_KEY`` otherwise.
    """
    khaya = client if client is not None else _client()

    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[KhayaClient]:
        try:
            yield khaya
        finally:
            await khaya.http_client.aclose()

    mcp: MCPServer = MCPServer(
        name="khaya",
        version=__version__,
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
    )

    @mcp.tool()
    @_report_sdk_errors
    async def translate(
        text: str,
        language_pair: str = "eng-twi",
        model: str | None = None,
        phrases: dict[str, str] | None = None,
        glossary: dict[str, str] | None = None,
        keep: list[str] | None = None,
    ) -> dict[str, Any]:
        """Translate text between English and African languages.

        language_pair is "<source>-<target>" using ISO 639-3 codes, e.g.
        "eng-twi" (English to Twi) or "twi-eng". The default model pairs each
        language with English. With model="pra-mt" any two of its languages
        work directly, e.g. "hau-yor"; call list_languages("translation",
        model="pra-mt") for them.

        phrases (whole text -> fixed translation), glossary (term -> forced
        translation) and keep (terms to leave untranslated) need a model that
        supports them, such as "pra-mt". They are best effort: phrases apply
        reliably, but glossary and keep entries are often ignored without a
        warning, so check the text if a term must appear.

        Returns the translation, any API warnings, and the model that answered.
        """
        terms = None
        if phrases or glossary or keep:
            terms = CustomTerms(phrases=phrases or {}, glossary=glossary or {}, keep=keep or [])
        result = await khaya.atranslate(text, language_pair, model=model, custom_terms=terms)
        return {"text": result.text, "warnings": result.warnings, "model": result.model}

    @mcp.tool()
    @_report_sdk_errors
    async def transcribe(
        audio_path: str,
        language: str = "twi",
        timestamps: Granularity | None = None,
        model: str | None = None,
        key_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        """Transcribe an audio file to text.

        audio_path must be an ABSOLUTE path — this server runs with its own
        working directory, so relative paths will not resolve. language is the
        spoken language,
        ISO 639-3, e.g. "twi". Set timestamps to "word" or "segment" to also
        get start/end offsets in seconds.

        key_terms lists words likely to be spoken (brand, product, place or
        customer names) so they are spelled correctly. They are hints, not
        guarantees; put the most important first (only about 25 are used).

        Returns the transcript, any advisories from the API, the model that
        answered, and timings when requested.
        """
        result = await khaya.atranscribe(
            audio_path, language, timestamps, model=model, key_terms=key_terms
        )
        return {
            "text": result.text,
            "warnings": result.warnings,
            "model": result.model,
            "timings": asdict(result.timings) if result.timings else None,
        }

    @mcp.tool()
    @_report_sdk_errors
    async def synthesize(
        text: str,
        output_path: str,
        language: str = "twi",
        speaker: str | None = None,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
    ) -> dict[str, Any]:
        """Generate speech from text and write it to an audio file.

        output_path must be an ABSOLUTE path in an existing directory — this
        server runs with its own working directory. Match its extension to
        audio_format: "wav" (default), "mp3" or "ogg".
        language is ISO 639-3, e.g. "twi". speaker selects a voice; voices
        depend on the model and language, so call list_speakers rather than
        guessing. Omit it for the API default.

        model="volta-tts" is the newer voice model. tone_marks=True (volta-tts
        only) reads typed tone marks (á high, à low) and treats words in { }
        as English. Returns the path written and the audio's format and
        model — the audio is not returned inline.
        """
        result = await khaya.asynthesize(
            text,
            language,
            speaker,
            model=model,
            audio_format=audio_format,
            tone_marks=tone_marks,
        )
        result.save(output_path)
        return {"path": output_path, "audio_format": result.audio_format, "model": result.model}

    @mcp.tool()
    @_report_sdk_errors
    async def list_languages(
        service: Service, refresh: bool = False, model: str | None = None
    ) -> dict[str, Any]:
        """List the language codes a service accepts.

        Use this instead of guessing a code. service is "translation" (returns
        source-target pairs), "asr", or "tts". Set refresh to fetch the live
        catalogue from the API rather than the codes bundled with this
        release. Pass model to list that model's languages (always live); for
        translation this returns single codes, and any two can be paired.
        """
        if model is not None:
            languages = await khaya.alanguages(service, model=model)
            return {"service": service, "model": model, "codes": sorted(x.code for x in languages)}
        if refresh and service != "translation":
            # Translation publishes single codes, not the pairs its default model takes.
            languages = await khaya.alanguages(service)
            return {"service": service, "codes": sorted(x.code for x in languages)}
        return {"service": service, "codes": sorted(_CATALOGUES[service])}

    @mcp.tool()
    @_report_sdk_errors
    async def list_models(service: Service) -> dict[str, Any]:
        """List the models a service offers, and the one used by default.

        service is "translation", "asr" or "tts". Pass a listed name as the
        model argument of translate, transcribe or synthesize.
        """
        catalogue = await khaya.amodels(service)
        return {"service": service, "models": catalogue.models, "default": catalogue.default}

    @mcp.tool()
    @_report_sdk_errors
    async def list_speakers(language: str, model: str | None = None) -> dict[str, Any]:
        """List the text-to-speech voices for a language, and optionally a model.

        Voices depend on both: for example volta-tts adds "female_high" for
        Twi. Use a listed name as synthesize's speaker.
        """
        speakers = await khaya.aspeakers(language, model=model)
        return {"language": language, "model": model, "speakers": speakers}

    return mcp


__all__ = ["APIError", "AuthenticationError", "MissingAPIKeyError", "build_server"]
