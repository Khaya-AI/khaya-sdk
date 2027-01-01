from collections.abc import Sequence
from types import TracebackType

from khaya.config import Settings
from khaya.models import (
    AudioFormat,
    CustomTerms,
    Language,
    ModelCatalogue,
    Service,
    SynthesisResult,
    TranscriptionResult,
    TranslationResult,
)
from khaya.services.asr import AsrService, AudioInput, Granularity
from khaya.services.base_api import BaseApi
from khaya.services.catalogue import CatalogueService
from khaya.services.translation import TranslationService
from khaya.services.tts import TtsService
from khaya.streams import AsyncSynthesisStream, SynthesisStream


class KhayaClient:
    """High-level interface to the Khaya API.

    Provides translation, automatic speech recognition (ASR), and
    text-to-speech (TTS) for African languages.

    Args:
        api_key: Your Khaya API key. Defaults to the ``KHAYA_API_KEY``
            environment variable.
        config: Optional pre-built Settings instance. When provided,
            ``api_key`` is ignored.

    Example::

        from khaya import KhayaClient

        with KhayaClient() as khaya:  # reads KHAYA_API_KEY
            result = khaya.translate("Hello", "en-tw")
            print(result.text)

    Async example::

        async with KhayaClient(api_key) as khaya:
            result = await khaya.atranslate("Hello", "en-tw")
            print(result.text)
    """

    def __init__(
        self,
        api_key: str | None = None,
        config: Settings | None = None,
    ) -> None:
        if config is None:
            # Settings(api_key=None) would override KHAYA_API_KEY.
            config = Settings(api_key=api_key) if api_key is not None else Settings()
        self.config = config
        self.http_client = BaseApi(self.config)
        self.translation = TranslationService(self.http_client)
        self.asr = AsrService(self.http_client)
        self.tts = TtsService(self.http_client)
        self.catalogue = CatalogueService(self.http_client)

    # --- Sync context manager ---

    def __enter__(self) -> "KhayaClient":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.http_client.close()

    # --- Async context manager ---

    async def __aenter__(self) -> "KhayaClient":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.http_client.aclose()

    # --- Sync API ---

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
            language_pair: Source-target language pair (e.g. ``"eng-twi"``).
                With ``model="pra-mt"`` neither side needs to be English.
            model: The model to use, e.g. ``"pra-mt"``. Omit it for the API
                default.
            custom_terms: Wording rules for this request. Best effort, and
                needs a model that supports them; see `CustomTerms`.
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            TranslationResult with ``.text``, ``.source_language``,
            ``.target_language``, ``.warnings`` and ``.model``.
        """
        return self.translation.translate(
            text, language_pair, model=model, custom_terms=custom_terms, timeout=timeout
        )

    def transcribe(
        self,
        audio: AudioInput | None = None,
        language: str = "twi",
        timestamps: Granularity | None = None,
        *,
        model: str | None = None,
        key_terms: Sequence[str] | None = None,
        timeout: float | None = None,
        audio_file_path: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe an audio file to text.

        Args:
            audio: Path to the audio file, the audio as bytes, or a file
                object opened in binary mode.
            language: Language spoken in the audio (e.g. ``"twi"`` for Twi).
            timestamps: Request alignment data — ``"word"`` or ``"segment"``.
                Word timestamps can change the transcript slightly.
            model: The model to use, e.g. ``"birim-asr"``. Omit it for the
                API default.
            key_terms: Words likely to be spoken (brand, place or customer
                names) so they are spelled correctly. Hints, not guarantees;
                put the most important first.
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            TranscriptionResult with ``.text``, ``.language``, ``.warnings``,
            ``.model``, and ``.timings`` when requested.
        """
        return self.asr.transcribe(
            audio,
            language,
            timestamps,
            model=model,
            key_terms=key_terms,
            timeout=timeout,
            audio_file_path=audio_file_path,
        )

    def synthesize(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> SynthesisResult:
        """Synthesize speech from text.

        Args:
            text: The text to convert to speech.
            language: Target language code (e.g. ``"twi"`` for Asante Twi).
            speaker: Voice, e.g. ``"female"``. Voices depend on the model
                and language; ``speakers()`` lists them. The API rejects an
                unknown voice with ``INVALID_SPEAKER``.
            model: The model to use, e.g. ``"volta-tts"``. Omit it for the
                API default.
            audio_format: ``"wav"`` (the default), ``"mp3"`` or ``"ogg"``.
            tone_marks: Read typed tone marks and treat words in ``{ }`` as
                English. Needs a model that supports it, such as
                ``"volta-tts"``.
            timeout: Seconds to wait for this call, overriding
                ``Settings.timeout``.

        Returns:
            SynthesisResult with ``.audio`` bytes, ``.audio_format``,
            ``.model`` and a ``.save(path)`` helper.
        """
        return self.tts.synthesize(
            text,
            language,
            speaker,
            model=model,
            audio_format=audio_format,
            tone_marks=tone_marks,
            timeout=timeout,
        )

    def synthesize_stream(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> SynthesisStream:
        """Synthesize speech and receive the audio as it is generated.

        Takes the same arguments as `synthesize()`. Playback can start before
        the whole text is spoken, and the API accepts longer text when
        streaming. Use ``"wav"`` or ``"mp3"``. Streamed WAV is 16-bit PCM, and a
        chunk can end halfway through a sample.

        The request is sent when the ``with`` block opens, so API errors are
        raised there. Nothing is retried once audio starts to arrive.
        ``timeout`` bounds the wait for each chunk, not the whole stream.

        Example::

            with khaya.synthesize_stream(text, "twi", audio_format="mp3") as stream:
                for chunk in stream:
                    player.feed(chunk)

        Returns:
            SynthesisStream: iterate over it for ``bytes`` chunks, or call
            ``.save(path)``.
        """
        return self.tts.synthesize_stream(
            text,
            language,
            speaker,
            model=model,
            audio_format=audio_format,
            tone_marks=tone_marks,
            timeout=timeout,
        )

    def models(self, service: Service) -> ModelCatalogue:
        """List the models a service offers.

        Does not check your API key: the API answers listings for any key.

        Args:
            service: ``"translation"``, ``"asr"`` or ``"tts"``.

        Returns:
            ModelCatalogue with ``.models`` and ``.default``, the model used
            when you pass none (None if the service does not name one).

        Example::

            khaya.models("tts")  # ModelCatalogue(models=['multi', 'volta-tts'], default='multi')
        """
        return self.catalogue.models(service)

    def languages(self, service: Service, *, model: str | None = None) -> list[Language]:
        """List the languages a service accepts, live from the API.

        Args:
            service: ``"translation"``, ``"asr"`` or ``"tts"``.
            model: List the languages of this model instead of the default.

        Returns:
            Language entries with ``.code`` and ``.name``. The three services
            report languages in different shapes; this is the same for all.
        """
        return self.catalogue.languages(service, model=model)

    def speakers(self, language: str, *, model: str | None = None) -> list[str]:
        """List the TTS voices for a language.

        Voices depend on the model and the language, e.g. ``volta-tts`` adds
        ``"female_high"`` for Twi.

        Args:
            language: TTS language code, e.g. ``"twi"``.
            model: List the voices of this model instead of the default.
        """
        return self.catalogue.speakers(language, model=model)

    # --- Async API ---

    async def atranslate(
        self,
        text: str,
        language_pair: str = "en-tw",
        *,
        model: str | None = None,
        custom_terms: CustomTerms | None = None,
        timeout: float | None = None,
    ) -> TranslationResult:
        """Async version of `translate()`."""
        return await self.translation.atranslate(
            text, language_pair, model=model, custom_terms=custom_terms, timeout=timeout
        )

    async def atranscribe(
        self,
        audio: AudioInput | None = None,
        language: str = "twi",
        timestamps: Granularity | None = None,
        *,
        model: str | None = None,
        key_terms: Sequence[str] | None = None,
        timeout: float | None = None,
        audio_file_path: str | None = None,
    ) -> TranscriptionResult:
        """Async version of `transcribe()`."""
        return await self.asr.atranscribe(
            audio,
            language,
            timestamps,
            model=model,
            key_terms=key_terms,
            timeout=timeout,
            audio_file_path=audio_file_path,
        )

    async def asynthesize(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> SynthesisResult:
        """Async version of `synthesize()`."""
        return await self.tts.asynthesize(
            text,
            language,
            speaker,
            model=model,
            audio_format=audio_format,
            tone_marks=tone_marks,
            timeout=timeout,
        )

    def asynthesize_stream(
        self,
        text: str,
        language: str,
        speaker: str | None = None,
        *,
        model: str | None = None,
        audio_format: AudioFormat | None = None,
        tone_marks: bool = False,
        timeout: float | None = None,
    ) -> AsyncSynthesisStream:
        """Async version of `synthesize_stream()`. Open it with ``async with``.

        Example::

            async with khaya.asynthesize_stream(text, "twi", audio_format="mp3") as stream:
                async for chunk in stream:
                    player.feed(chunk)
        """
        return self.tts.asynthesize_stream(
            text,
            language,
            speaker,
            model=model,
            audio_format=audio_format,
            tone_marks=tone_marks,
            timeout=timeout,
        )

    async def amodels(self, service: Service) -> ModelCatalogue:
        """Async version of `models()`."""
        return await self.catalogue.amodels(service)

    async def alanguages(self, service: Service, *, model: str | None = None) -> list[Language]:
        """Async version of `languages()`."""
        return await self.catalogue.alanguages(service, model=model)

    async def aspeakers(self, language: str, *, model: str | None = None) -> list[str]:
        """Async version of `speakers()`."""
        return await self.catalogue.aspeakers(language, model=model)
