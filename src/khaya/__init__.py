import logging
from importlib.metadata import version

from .constants import (
    SUPPORTED_ASR_LANGUAGES,
    SUPPORTED_LANGUAGE_PAIRS,
    SUPPORTED_TTS_LANGUAGES,
    SUPPORTED_TTS_SPEAKERS,
)
from .exceptions import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    ASRTranscriptionError,
    AuthenticationError,
    BadRequestError,
    InsufficientCreditsError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    TranslationError,
    TTSGenerationError,
    UnsupportedMediaTypeError,
)
from .khaya_client import KhayaClient
from .models import (
    CustomTerms,
    Language,
    ModelCatalogue,
    SegmentTiming,
    SynthesisResult,
    Timings,
    TranscriptionResult,
    TranslationResult,
    Usage,
    WordTiming,
)
from .streams import AsyncSynthesisStream, SynthesisStream

__version__ = version("khaya")

# SDK logging convention: let the consuming application configure handlers.
logging.getLogger("khaya").addHandler(logging.NullHandler())

__all__ = [
    "KhayaClient",
    "__version__",
    # Result types
    "TranslationResult",
    "TranscriptionResult",
    "SynthesisResult",
    "Usage",
    "Timings",
    "WordTiming",
    "SegmentTiming",
    "SynthesisStream",
    "AsyncSynthesisStream",
    "ModelCatalogue",
    "Language",
    # Request options
    "CustomTerms",
    # Exceptions
    "APIError",
    "APIConnectionError",
    "APITimeoutError",
    "AuthenticationError",
    "BadRequestError",
    "PermissionDeniedError",
    "NotFoundError",
    "InsufficientCreditsError",
    "PayloadTooLargeError",
    "UnsupportedMediaTypeError",
    "RateLimitError",
    "ServerError",
    "TranslationError",
    "TTSGenerationError",
    "ASRTranscriptionError",
    # Reference data
    "SUPPORTED_LANGUAGE_PAIRS",
    "SUPPORTED_ASR_LANGUAGES",
    "SUPPORTED_TTS_LANGUAGES",
    "SUPPORTED_TTS_SPEAKERS",
]
