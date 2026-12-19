# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.1](https://github.com/Khaya-AI/khaya-sdk/compare/v0.5.0...v0.5.1) (2026-12-19)


### Bug Fixes

* list translation pairs with ISO 639-3 codes ([#93](https://github.com/Khaya-AI/khaya-sdk/issues/93)) ([4e40b09](https://github.com/Khaya-AI/khaya-sdk/commit/4e40b09ea811777c9b0a859e0419eef70a6a5fcb))

## [0.5.0](https://github.com/Khaya-AI/khaya-sdk/compare/v0.4.0...v0.5.0) (2026-12-19)

Opt into Khaya's newer models: `pra-mt` for translation and `volta-tts` for
speech, and use the new `birim-asr` features. They are opt-in: the API's
defaults are unchanged, and the SDK sends no `model` unless you pass one, so it
follows the API when its defaults change. See
[Choosing a Model](https://khaya-sdk.readthedocs.io/en/latest/guides/models/).

Highlights: `model=` on every method; `CustomTerms` for translation and
`key_terms=` for transcription (both best effort); tone marks, MP3/OGG output
and streaming (`synthesize_stream`); `models()`, `languages()` and
`speakers()`; the answering model on every result; error classes by cause and
a per-call `timeout`; audio as bytes or file objects in `transcribe`.

### ⚠ BREAKING CHANGES

* The SDK no longer checks TTS voices itself, because they depend on the model
  and language (it blocked `female_high`). An unknown `speaker` now raises
  `BadRequestError` from the API, with `INVALID_SPEAKER` in `detail_codes`,
  instead of `TTSGenerationError` before the request. Both subclass `APIError`:
  catch that to handle either.

### Deprecated

* `transcribe(audio_file_path=...)`: pass the path, bytes or a binary file
  object as the first argument, `audio`. The old keyword warns and still works.

### Features

* accept bytes and file objects in transcribe ([#83](https://github.com/Khaya-AI/khaya-sdk/issues/83)) ([fc5bd23](https://github.com/Khaya-AI/khaya-sdk/commit/fc5bd23c01d0109c0e0aa879883e08ae47283ab1))
* add custom terms to translate and key terms to transcribe ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* add error classes by cause, per-call timeouts and looser config ([#82](https://github.com/Khaya-AI/khaya-sdk/issues/82)) ([963ff0a](https://github.com/Khaya-AI/khaya-sdk/commit/963ff0a1544616960bc30fd0fca297578dc43e80))
* add model selection to translate, transcribe and synthesize ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* add model, language and speaker discovery ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* add TTS tone marks, MP3 and OGG output ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* expose the new models in the MCP tools ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* let the API validate TTS voices ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* report the answering model on results ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* stream synthesized speech ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))


### Bug Fixes

* parse list-form 422 bodies and retry timed-out GETs ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))
* stop retrying timed-out requests and harden client lifecycle ([#81](https://github.com/Khaya-AI/khaya-sdk/issues/81)) ([e484c5d](https://github.com/Khaya-AI/khaya-sdk/commit/e484c5d47050b7b956ac0420af2a419f38e2bec0))


### Documentation

* document the new models and their features ([bac4edc](https://github.com/Khaya-AI/khaya-sdk/commit/bac4edc7a29204b30149b493819e8f52766ef7e5))

## [0.4.0](https://github.com/Khaya-AI/khaya-sdk/compare/v0.3.0...v0.4.0) (2026-11-21)

Moves the SDK to the new Khaya platform. This is a breaking release (0.4.0):
the old Azure APIM host and `Ocp-Apim-Subscription-Key` auth no longer work
with it.

### Changed (breaking)

- The default `base_url` is `https://api.khaya.ai` (was
  `https://translation-api.ghananlp.org`).
- The API key is sent as `Authorization: Bearer <key>` (was the
  `Ocp-Apim-Subscription-Key` header).
- Routes are now `/translate/v1/translate`, `/asr/v1/transcribe` and
  `/tts/v1/synthesize`.
- `Settings.translation_version`, `asr_version` and `tts_version` (and their
  `KHAYA_*_VERSION` variables) are removed; the platform has a single `v1`.
  `API_ENDPOINTS` is now a plain `service -> path` mapping, and the
  `TranslationVersion`, `AsrVersion` and `TtsVersion` types are gone.
- Language catalogues for the MCP `list_languages` refresh come from
  `/asr/v1/languages` and `/tts/v1/languages`.

### Added

- `KhayaClient()` reads the key from `KHAYA_API_KEY` when none is passed.
- `InsufficientCreditsError` (HTTP 402), raised when the account's credit
  balance cannot cover a request. Not retried. The message names the
  balance, the estimated cost and the top-up link.
- `PayloadTooLargeError` (HTTP 413, platform code `REQUEST_TOO_LARGE`) and
  `UnsupportedMediaTypeError` (HTTP 415, `UNSUPPORTED_MEDIA_TYPE`). Neither is
  retried. Both are exported from `khaya`.
- `ServerError` (HTTP 5xx), a subclass of `APIError`, raised once the retries
  for a 500, 502, 503 or 504 run out. Existing `except APIError` handlers keep
  working.
- Every error carries `code`, `details` and `activity_id`. When the body has no
  request ID, as with a 413 from the gateway, `activity_id` falls back to the
  `X-Khaya-Request-Id` or `X-Correlation-ID` response header.
- `Usage`, available as `result.usage` on translation, ASR and TTS results. It
  reads the gateway's `X-Estimated-Credit-Cost`, `X-RateLimit-Limit-Minute`,
  `X-RateLimit-Remaining-Minute`, `X-Free-Credits-Remaining`,
  `X-Khaya-Request-Id` and `X-Correlation-ID` headers, and is `None` when none
  are sent.

### Fixed

- The MCP server failed its error test on mcp 2.2.0. From mcp 2.1 a tool that
  raises anything but `ToolError` is treated as a crash and the model sees only
  `Error executing tool <name>`. SDK errors are now re-raised as `ToolError`
  with their full message, so the model still sees the valid speakers, the
  top-up link and the request ID.
- Errors from the platform gateway, `{"detail": {"error": ..., "message": ...}}`,
  came back as a bare `HTTP 401` with no `code`. `code`, `message`, `details`
  and `activity_id` (the gateway's `request_id`) are now populated from it.
- `translate()` accepts a `{"text": ...}` response as well as a bare string.
  The API returns the object for its newer request format.
- The MCP `list_languages(refresh=True)` built `//asr/...` URLs when
  `base_url` ended with a slash.
- The TTS guide repeated its speaker section three times with contradictory
  claims (that the API ignores `speaker`, and that it accepts any value). It
  now has one section: the speakers produce distinct voices, and the API
  rejects an unknown one with `INVALID_SPEAKER`.
- ASR uploads were sent as `application/json`, which the gateway rejects with
  `415 UNSUPPORTED_MEDIA_TYPE`. The upload now declares `audio/*` or `video/*`
  from the file extension, falling back to `application/octet-stream`.
- Locked dependencies with security advisories are upgraded: PyJWT,
  certifi, urllib3, httpx2, mcp 2.3.0 and others.

### Migration from 0.3.x

1. Upgrade with `pip install -U khaya`.
2. The old APIM host `translation-api.ghananlp.org` and the
   `Ocp-Apim-Subscription-Key` header are gone. The SDK now calls
   `https://api.khaya.ai` and sends `Authorization: Bearer <key>`. Remove any
   `base_url` override that points at the old host, or set it to
   `https://api.khaya.ai`.
3. Use an API key from the Khaya platform (see https://docs.khaya.ai). An old
   APIM subscription key will get a 401.
4. Set the key in the `KHAYA_API_KEY` environment variable, or pass it to
   `KhayaClient(...)`. `KHAYA_BASE_URL`, `KHAYA_TIMEOUT` and
   `KHAYA_RETRY_ATTEMPTS` are also read.
5. Delete `translation_version`, `asr_version` and `tts_version` from your
   `Settings(...)` calls and any `KHAYA_*_VERSION` variables. Passing one now
   raises a validation error. The routes are `/translate/v1/translate`,
   `/asr/v1/transcribe` and `/tts/v1/synthesize`.
6. If you call the API through your own HTTP code, errors now arrive as
   `{"detail": {"error": ..., "message": ..., "details": [...], "request_id": ...}}`.
   The SDK parses that envelope for you. Catch `InsufficientCreditsError`,
   `PayloadTooLargeError`, `UnsupportedMediaTypeError` and `ServerError`, or
   keep catching `APIError`, which they all extend.

---

## [0.3.0] — 2026-08-08

Two features: an MCP server that puts Khaya inside AI clients, and per-service
API version selection. No breaking changes — `transcribe()` gains optional
arguments and result fields, everything else is additive.

### Fixed

- Whitespace-only text is rejected before the request. The API bills it and
  returns invented speech — `translate("  ", "eng-twi")` produced a paragraph
  of unrelated Twi.
- `SynthesisResult.save()` raised a bare `[Errno 2] No such file or directory`
  when the destination directory was missing. It now raises
  `TTSGenerationError` naming the missing directory.
- The MCP `transcribe` and `synthesize` tool descriptions now state that paths
  must be absolute. The server runs with its own working directory, so a
  relative path from the user's project does not resolve.
- **TTS `speaker` never reached the API.** The wire field is `speaker_id`; the
  SDK sent `speaker`, which the API silently drops — no error, no change of
  voice. Every call since the parameter shipped in 0.2.0 used the default
  voice regardless of what was passed. Corrected, and confirmed acoustically:
  `female` now measures ~203 Hz median pitch against ~150 Hz for `male_low`
  in Twi, where previously all values produced ~148 Hz.

  This was invisible for two reasons worth recording. The API ignores unknown
  body fields rather than rejecting them, so `speaker="robot"` returned 200.
  And the SDK validated the speaker client-side, so no request ever reached
  the API's own `INVALID_SPEAKER` check that would have exposed the wrong
  field name. An integration test now asserts the API validates
  `speaker_id`, which only passes if the SDK sends the key the API reads.

### Added

- **MCP server** — `pip install khaya[mcp]` provides a `khaya-mcp` console
  script that exposes translation, ASR and TTS as tools to Claude Desktop,
  Claude Code, Cursor and other MCP clients. Four tools: `translate`,
  `transcribe`, `synthesize`, and `list_languages`, the last so a model looks
  a code up rather than guessing between `tw`, `twi` and `eng-twi`. The `mcp`
  dependency lives behind the extra; a plain install is unaffected.
- `Settings.translation_version` and `Settings.tts_version` alongside
  `asr_version`, so every service's API version is selectable. Defaults are
  `v1`, `v3`, `v1` — the versions measured as best. Also readable from
  `KHAYA_TRANSLATION_VERSION`, `KHAYA_ASR_VERSION` and `KHAYA_TTS_VERSION`.
- `khaya.config.API_ENDPOINTS` maps `(service, version)` to a path. TTS
  renamed its route between versions — `/tts/v2/tts` is a 404 while
  `/tts/v2/synthesize` works — so a version is not a substitutable string.
  Previously translation and TTS had their versions welded into an f-string
  and could not be changed at all. Integration tests exercise all seven
  version combinations against the live API.
- **ASR now calls API v3.** Same latency as v1 (measured 0.65s on a 1.2s clip,
  3.1s on a 22.8s clip) but a structured response the SDK can read.
- `TranscriptionResult.warnings` — advisories from the API, such as the notice
  that `tw` is a deprecated legacy code for `twi`. Also logged at `WARNING`.
  Always empty on `asr_version="v1"`, which returns a bare string.
- `transcribe(..., timestamps="word" | "segment")` returns alignment data on
  `TranscriptionResult.timings`: `unit`, `granularity`, and a list of
  `WordTiming` or `SegmentTiming` with `start`/`end` offsets in seconds.
  `Timings`, `WordTiming` and `SegmentTiming` are exported from `khaya`.
- `Settings.asr_version` (`v1`, `v2`, `v3`; default `v3`), also readable from
  `KHAYA_ASR_VERSION`.

### Changed

- The default `language` for `transcribe()`/`atranscribe()` is now `"twi"`
  rather than `"tw"`. Both work; `tw` is the legacy form the API asks callers
  to move away from.
- Translation and TTS stay on v1 deliberately: v2 of each is identical to v1
  in response shape, latency and output, so there is nothing to gain. Neither
  service has a v3.

---

## [0.2.1] — 2026-08-07

Documentation, packaging and tooling only. No behaviour changes.

### Added

- The Khaya logo in the README header and as the documentation site logo and
  favicon.

- `docs/languages.md` — one reference page for translation pairs, ASR and TTS
  languages, and TTS speakers, generated from the API's catalogues. Guides and
  the README link to it instead of carrying their own copies, and a test pins
  it to `khaya.constants` so the two cannot drift.
- `internals.md` documents which API version each service calls, and what the
  newer versions offer.

### Fixed

- `internals.md` still described the exponential backoff as uncapped.
- The docs site landing page carried a dead `badge.fury.io` version badge and
  described the product as the "GhanaNLP Khaya API" while the README called it
  the "Khaya AI API".
- The getting-started TTS example used `"tw"`, which is absent from the TTS
  language table, and wrote the audio by hand rather than using
  `SynthesisResult.save()`.
- `PRINCIPLES.md` rule 3 still required `httpx.Response` returns and TypedDicts,
  contradicting the typed results introduced in 0.2.0; rule 13 described
  integration tests as skipped in CI, which the scheduled smoke run changed.
- The README's PyPI version badge pointed at `badge.fury.io`, which now returns
  an empty response — the badge rendered broken, or as a stale cached `0.1.1`.
  All badges are served by shields.io and read live package metadata.
- `release.yml` and `smoke.yml` were left on `actions/checkout@v4` and
  `astral-sh/setup-uv@v4` when the dependency bumps moved `ci.yml` to v7; both
  predated those workflow files.

### Changed

- The README's three language tables are replaced by a summary and a link to
  the new reference page, cutting roughly 95 lines from the page.
- Dependency bumps: `pydantic` 2.13.4, `pydantic-settings` 2.14.2,
  `pre-commit` 4.6.1, and the dev-tooling group (`ruff` 0.16.1, `mypy` 2.3.0,
  and others).

---

## [0.2.0] — 2026-08-07

This release changes the return type of every API method and removes
client-side language validation. See **Changed** for the migration notes.

### Added

- Typed result objects: `TranslationResult`, `TranscriptionResult`, `SynthesisResult` — methods no longer return raw `httpx.Response`.
- `SynthesisResult.save(path)` helper for writing audio bytes to a file.
- `TranslationResult.source_language` and `TranslationResult.target_language` attributes.
- Speaker selection for TTS: `synthesize(text, language, speaker=...)` and `asynthesize(...)` accept `"male_low"`, `"male_high"`, or `"female"`. Omitted, the API picks its default. An unrecognised speaker raises `TTSGenerationError` before the request is sent — the API accepts any string here and silently substitutes its default voice, so a typo would otherwise be invisible. `SUPPORTED_TTS_SPEAKERS` lists the values, sourced from `/tts/v1/speakers`.
- `APIError.code`, `APIError.details`, and `APIError.activity_id` — the API's structured error envelope is now parsed instead of discarded. `activity_id` is the server-side correlation ID to quote in support requests.
- Translation pairs for Luo (`en-luo`/`luo-en`), Kimeru (`en-mer`/`mer-en`), and Kusaal (`en-kus`/`kus-en`).
- ASR support for Buli (`bwu`) and Kinyarwanda (`kin`), which the reference list had never carried.
- Integration tests that pin `SUPPORTED_ASR_LANGUAGES`, `SUPPORTED_TTS_LANGUAGES`, and `SUPPORTED_TTS_SPEAKERS` to the live `/asr/v3/languages`, `/tts/v2/languages`, and `/tts/v1/speakers` catalogues, so reference data that drifts fails the scheduled smoke run.
- Structured logging across all modules using `logging.getLogger(__name__)`:
  - `khaya.services.base_api` — HTTP attempt number, retryable status codes, backoff duration, transport errors, successful response status.
  - `khaya.services.translation` — character count and language pair per request.
  - `khaya.services.asr` — language and audio file size per request.
  - `khaya.services.tts` — character count, language, and output audio size per request.
- `SUPPORTED_LANGUAGE_PAIRS`, `SUPPORTED_ASR_LANGUAGES`, `SUPPORTED_TTS_LANGUAGES`, and `SUPPORTED_TTS_SPEAKERS` are exported from the top-level package; they previously had to be imported from `khaya.constants`.
- `NullHandler` on the `khaya` logger in `__init__.py` — SDK is silent by default.
- MkDocs Material documentation site with guides, API reference, and architecture diagrams.
- Scheduled live smoke tests (`.github/workflows/smoke.yml`) that exercise the real endpoints daily and open an issue when they break. Unit tests mock every HTTP call, so they stay green through a backend outage.

### Changed

- **Return types.** `translate()`/`atranslate()` return `TranslationResult`, `transcribe()`/`atranscribe()` return `TranscriptionResult`, and `synthesize()`/`asynthesize()` return `SynthesisResult`, all in place of `httpx.Response`. Callers reading `response.json()["type"]` should read `result.text`; callers reading `response.content` from TTS should read `result.audio`.
- **Removed client-side language validation.** The SDK no longer emits a `UserWarning` for language codes absent from its constants. The API accepts multiple spellings per language (`en-tw`, `en-twi` and `eng-twi` all work) and gains languages independently of SDK releases, so the check produced false warnings on valid calls. `SUPPORTED_*` constants remain as reference data. Unsupported codes are reported by the API as an `APIError` with `code="VALIDATION_FAILED"`.
- Default `base_url` is `https://translation-api.ghananlp.org` (was `https://translation.ghananlp.org`, which no longer serves the API).
- **Settings now read `KHAYA_`-prefixed environment variables** — `KHAYA_API_KEY`, `KHAYA_BASE_URL`, `KHAYA_TIMEOUT`, `KHAYA_RETRY_ATTEMPTS`. Previously only `api_key` was bound by name and the remaining fields matched *unprefixed* `BASE_URL`, `TIMEOUT` and `RETRY_ATTEMPTS`, so a `BASE_URL` set for an unrelated application silently redirected the API key and every request body to that host. `KhayaClient(api_key)` still requires the key explicitly.
- Non-JSON success bodies (e.g. an HTML page from the gateway on a 200) now raise `APIError` instead of leaking a raw `json.JSONDecodeError`.
- `synthesize()`/`asynthesize()` verify the response is audio before returning it, raising `TTSGenerationError` otherwise. The gateway serves HTML error pages with a `200`, and TTS never decodes JSON, so those bodies were previously returned as `SynthesisResult.audio` and written to disk by `save()` as a `.wav` containing HTML.
- HTML error pages are summarised by their `<title>` rather than embedding kilobytes of markup in the exception message.
- `Retry-After` delays are capped at 60s (`MAX_RETRY_AFTER_SECONDS`). Previously a server sending `Retry-After: 86400` would block the caller for 24 hours per attempt. The exponential backoff now shares that cap — uncapped, `retry_attempts=10` meant roughly 8.5 minutes of uninterruptible sleeping.
- HTTP clients are created lazily. A purely synchronous caller no longer allocates — and leaks — an unused `AsyncClient`, and vice versa; `aclose()` now closes both.
- `Settings.retry_attempts` must be `>= 1` and `Settings.timeout` must be `> 0`. `retry_attempts=0` previously skipped the request entirely and then raised "Request failed after retries".

### Fixed

- The ASR/TTS language `ada` is named **Dangme**, not "Adangme", in `constants.py` and in the README and guide language tables.
- `KhayaClient` docstring no longer claims the API key can be supplied via the `KHAYA_API_KEY` environment variable — the constructor requires it explicitly.
- **Nine ASR language codes were wrong and rejected by the API**: `en_gh`, `gon`, `kas`, `kon_k`, `kon_l`, `mam`, `pid`, `wal`, `wo`. They are misspellings, not missing languages — each has an ISO 639-3 equivalent the API accepts, now used instead: `eng`, `gjn`, `xsm`, `xon_likoonli`, `xon_likpakpaanl`, `maw`, `pcm`, `wlx`, `wol`. `SUPPORTED_TTS_LANGUAGES` was also missing `eng`.
- Corrected provenance comments in `constants.py`. `/asr/v3/languages` and `/tts/v2/languages` both serve live catalogues and the lists are now generated from them; only `/asr/v1/languages` 404s. The previous claim that `/tts/v1/languages` returns 403 was wrong — it returns 200.
- The integration suite asserted against the pre-0.2.0 `httpx.Response` contract and an obsolete base URL, so it failed against the live API regardless of API health. It now asserts the SDK's public shape.
- The TTS "synthesizing longer text" recipe concatenated WAV files with `b"".join(...)`. Every chunk carries its own RIFF header, so the result was unplayable. The guide now decodes and rewrites a single stream.
- `docs/getting-started.md` recommended `http_client.close()` for manual lifecycle management, which leaves an `AsyncClient` open. It now points at `aclose()`.
- Sphinx `:meth:`/`:class:` roles in docstrings rendered as literal text under mkdocstrings, which is configured for Google style.
- `smoke.yml` passed vacuously when `KHAYA_API_KEY` was unset — every test skipped and the job went green. It now fails.
- `release.yml` validated the version only on the tag path. A manual dispatch to PyPI checked nothing; it now requires the checked-out commit to carry the matching tag.
- `internals.md` claimed the service layer builds "the correct JSON body or multipart form". ASR posts raw bytes.
- `test_config_from_env_file` set the environment variable it was using the `.env` file to test, so it passed whether or not the file was read.

### Removed

- `warn_if_unknown()` from `khaya.utils` — the client-side validation helper it backed is gone.
- `logger.py` — logging setup moved to `__init__.py`.
- `ABC` base class from `BaseApi` (no abstract methods existed).

---

## [0.1.1] — 2026-03-12

### Fixed

- Packaging metadata only; no functional changes.

---

## [0.1.0] — 2026-03-08

### Added

- `KhayaClient` with synchronous and asynchronous API for translation, ASR, and TTS.
- `translate(text, language_pair)` — text translation across African language pairs.
- `transcribe(audio_file_path, language)` — speech-to-text from `.wav` audio.
- `synthesize(text, language)` — text-to-speech returning raw audio bytes.
- Async counterparts: `atranslate`, `atranscribe`, `asynthesize`.
- Sync and async context manager support (`with`/`async with`).
- Structured exception hierarchy: `APIError`, `AuthenticationError`,
  `RateLimitError`, `TranslationError`, `TTSGenerationError`, `ASRTranscriptionError`.
- Exponential backoff retry logic with jitter for transient failures (429, 5xx).
- `Retry-After` header support for rate-limit responses.
- Pydantic-based `Settings` with HTTPS enforcement and strict field validation.
- `SUPPORTED_LANGUAGE_PAIRS`, `SUPPORTED_ASR_LANGUAGES`, `SUPPORTED_TTS_LANGUAGES` constants.
- MIT license.
