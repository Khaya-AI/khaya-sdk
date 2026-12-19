# How it works

This page is for contributors and advanced users who want to understand the SDK's internals.

## Request flow

Every API call follows the same path through three layers:

```mermaid
flowchart TD
    A([Your code]) --> B[KhayaClient]
    B --> C{Which service?}
    C -->|translate / atranslate| D[TranslationService]
    C -->|transcribe / atranscribe| E[AsrService]
    C -->|synthesize / asynthesize / synthesize_stream| F[TtsService]
    C -->|models / languages / speakers| S[CatalogueService]
    D & E & F & S --> G[BaseApi\nrequest / arequest / open_stream]
    G --> H{Attempt}
    H -->|success 2xx| I([TranslationResult / TranscriptionResult / SynthesisResult])
    H -->|retryable\n429 · 5xx · network| J[Backoff & retry]
    J --> H
    H -->|401| K([AuthenticationError])
    H -->|402| N([InsufficientCreditsError])
    H -->|413| P([PayloadTooLargeError])
    H -->|415| Q([UnsupportedMediaTypeError])
    H -->|429 — retries exhausted| L([RateLimitError])
    H -->|5xx — retries exhausted| R([ServerError])
    H -->|other error| M([APIError])
```

## Layers

### KhayaClient

The public entry point. Holds one instance of each service and delegates every method call to the appropriate service. Also owns the context manager lifecycle — closing the underlying HTTP clients on exit.

### Service layer

`TranslationService`, `AsrService`, and `TtsService` each handle one concern:

- **Input validation** — raises a service-specific exception (`TranslationError`, etc.) before any HTTP call is made
- **No language validation** — language codes are passed through untouched. The API accepts multiple spellings per language and adds languages independently of SDK releases, so client-side checking produced false rejections of valid calls. The API is the authority; unsupported codes come back as an `APIError` with a `VALIDATION_FAILED` code.
- **Payload construction** — a JSON body for translation and TTS; ASR posts the raw audio bytes with the language as a query parameter
- **No model, voice or format validation** — like languages, these depend on the model and change between releases, so the API decides. The client checks only the shape of what it sends (types, empty text, a pair without `-`), plus the ASR key-term limits, because the gateway answers an oversized list by dropping the upload
- **Response validation** — TTS checks the body is audio (content-type or `RIFF` magic) before returning it. Translation and ASR decode JSON, raising `APIError` on a non-JSON 2xx
- **Model confirmation** — `khaya.services.metadata.answering_model()` reads `X-Model` (or the ASR body's `model`) and logs a warning when a requested model is not confirmed
- **Authentication guard** — the `@check_authentication` decorator raises `AuthenticationError` immediately if no API key is configured

### BaseApi

The HTTP transport layer. Owns the `httpx.Client` (sync) and `httpx.AsyncClient` (async) instances and implements:

- **Retry loop** — up to `config.retry_attempts` attempts on retryable status codes (429, 500, 502, 503, 504) and connection failures; a timeout after sending is retried only for GET
- **Streaming** — `open_stream()` / `aopen_stream()` run the same retry loop until a successful response's headers arrive, then hand back the unread body as a `ByteStream`, so httpx stays inside the transport. A failure while reading the body raises `APIConnectionError` or `APITimeoutError` and is never retried
- **Backoff** — exponential backoff with jitter: `delay = 2^attempt + random(0, 1)` seconds, capped at 60s; a `Retry-After` header takes precedence and is capped the same way
- **Exception mapping** — converts HTTP error responses to the appropriate `APIError` subclass
- **Logging** — emits `DEBUG` on every attempt and successful response; `WARNING` on retries and transport errors

## Class structure

```mermaid
classDiagram
    class KhayaClient {
        +translate()
        +transcribe()
        +synthesize()
        +atranslate()
        +atranscribe()
        +asynthesize()
    }

    class BaseApi {
        +request()
        +arequest()
        -_sync_backoff()
        -_async_backoff()
        -_prepare_headers()
    }

    class TranslationService {
        +translate()
        +atranslate()
    }

    class AsrService {
        +transcribe()
        +atranscribe()
    }

    class TtsService {
        +synthesize()
        +asynthesize()
    }

    class APIError
    class APIConnectionError
    class APITimeoutError
    class BadRequestError
    class PermissionDeniedError
    class NotFoundError
    class AuthenticationError
    class InsufficientCreditsError
    class PayloadTooLargeError
    class UnsupportedMediaTypeError
    class RateLimitError
    class ServerError
    class TranslationError
    class TTSGenerationError
    class ASRTranscriptionError

    KhayaClient --> BaseApi : owns
    KhayaClient --> TranslationService : owns
    KhayaClient --> AsrService : owns
    KhayaClient --> TtsService : owns
    TranslationService --> BaseApi : uses
    AsrService --> BaseApi : uses
    TtsService --> BaseApi : uses

    APIError <|-- APIConnectionError
    APIConnectionError <|-- APITimeoutError
    APIError <|-- BadRequestError
    APIError <|-- PermissionDeniedError
    APIError <|-- NotFoundError
    APIError <|-- AuthenticationError
    APIError <|-- InsufficientCreditsError
    APIError <|-- PayloadTooLargeError
    APIError <|-- UnsupportedMediaTypeError
    APIError <|-- RateLimitError
    APIError <|-- ServerError
    APIError <|-- TranslationError
    APIError <|-- TTSGenerationError
    APIError <|-- ASRTranscriptionError
```

## Logger hierarchy

All loggers use `logging.getLogger(__name__)`, giving a clean namespace under `khaya`:

```
khaya                          ← NullHandler (silent by default)
├── khaya.services.base_api    ← HTTP attempts, retries, backoff, responses
├── khaya.services.translation ← char count, language pair
├── khaya.services.asr         ← language, model, key term count, audio size
├── khaya.services.tts         ← char count, language, model, format, audio size
└── khaya.services.metadata    ← unconfirmed models
```

See the [Logging guide](guides/logging.md) for how to enable and configure SDK logs.

## Exception mapping

| HTTP status | Exception raised |
|-------------|-----------------|
| 400, 422 | `BadRequestError` |
| 401 | `AuthenticationError` |
| 402 | `InsufficientCreditsError` (not retried) |
| 403 | `PermissionDeniedError` |
| 404 | `NotFoundError` |
| 413 | `PayloadTooLargeError` (not retried) |
| 415 | `UnsupportedMediaTypeError` (not retried) |
| 429 (retries exhausted) | `RateLimitError` |
| 500, 502, 503, 504 (retries exhausted), other 5xx | `ServerError` |
| Connection failure (retries exhausted) | `APIConnectionError` (status_code=0) |
| Timeout after the request was sent (not retried) | `APITimeoutError` (status_code=0) |
| 200 with a non-audio body (TTS) | `TTSGenerationError` |
| Connection drops or times out mid-stream (not retried) | `APIConnectionError` / `APITimeoutError` |
| 200 with a non-JSON body (translation, ASR) | `APIError` |
| Empty text / missing file / malformed option (before HTTP) | Service-specific exception |
| Missing API key (before HTTP) | `AuthenticationError` |

Error bodies are parsed from the platform gateway's envelope,
`{"detail": {"error", "message", "details", "request_id"}}`, into `code`,
`message`, `details` and `activity_id`. When `message` is absent the code
stands in for it, and a 402 builds one from the balance, estimated cost and
top-up link. The older `{"error": {...}}` and `{"statusCode", "message",
"activityId"}` envelopes are still read.

## API version

The Khaya platform publishes a single version, `v1`, for every service. The
roots live in `API_ROOTS` and the working routes in `API_ENDPOINTS`, both in
`khaya.config`; `Settings.roots` and `Settings.endpoints` resolve them against
`base_url`. Discovery calls `<root>/models`, `<root>/languages` and
`/tts/v1/speakers`.

| Service | Route |
|---------|-------|
| Translation | `/translate/v1/translate` |
| ASR | `/asr/v1/transcribe` |
| TTS | `/tts/v1/synthesize` |

Authentication is an `Authorization: Bearer` header built in
`BaseApi._prepare_headers()`. That method sets no `Content-Type`: httpx adds
`application/json` for `json=` bodies, and ASR uploads declare their own type
(`audio/*` or `video/*` from the file extension, else
`application/octet-stream`) because the gateway answers anything else with a
415.

`SUPPORTED_ASR_LANGUAGES` and `SUPPORTED_TTS_LANGUAGES` are generated from
`/asr/v1/languages` and `/tts/v1/languages`.
