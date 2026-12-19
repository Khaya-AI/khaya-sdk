import asyncio
import logging
import platform
import random
import re
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from importlib.metadata import version
from types import TracebackType
from typing import Any

import httpx

from khaya.config import Settings
from khaya.exceptions import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InsufficientCreditsError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    UnsupportedMediaTypeError,
)

logger = logging.getLogger(__name__)

# Status codes that warrant a retry.
_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})

# Identifies SDK traffic and its version to the platform.
_USER_AGENT = f"khaya-python/{version('khaya')} python/{platform.python_version()}"

# Timeouts once the request is on the wire. Every endpoint is a metered POST,
# and the server may still be processing it, so a retry can bill twice.
_AMBIGUOUS_TIMEOUTS = (httpx.ReadTimeout, httpx.WriteTimeout)

# Reads that change nothing and cost nothing, so a timeout is safe to retry.
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD"})

# Upper bound on a server-supplied Retry-After delay. Without a cap, a
# misconfigured or hostile server can block the caller indefinitely.
MAX_RETRY_AFTER_SECONDS = 60.0

# Error bodies are not always JSON — gateways return HTML pages. Keep the
# fallback message short rather than embedding a whole document.
_MAX_SNIPPET_CHARS = 200


def _non_json_message(response: httpx.Response) -> str:
    """Build a readable message from a non-JSON error body.

    Gateways return full HTML pages when a backend is unavailable; the useful
    signal is the page title, not several kilobytes of inline CSS.
    """
    prefix = f"HTTP {response.status_code}"
    text = response.text
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    if title:
        summary = " ".join(title.group(1).split())
        if summary:
            return f"{prefix}: {summary} (non-JSON response from the API gateway)"
    snippet = " ".join(text.split())[:_MAX_SNIPPET_CHARS]
    return f"{prefix}: {snippet}" if snippet else prefix


def _detail_message(detail: dict[str, Any], status: int) -> str:
    """Message for a platform error. Not every error code carries one.

    402 and 429 bodies carry numbers instead, which are what the caller needs
    to act on.
    """
    if detail.get("message"):
        return str(detail["message"])
    code = detail.get("error")
    if code == "INSUFFICIENT_CREDITS":
        message = "Insufficient credits"
        if "balance" in detail and "estimated_cost" in detail:
            message += f": balance {detail['balance']}, request costs ~{detail['estimated_cost']}"
        if detail.get("top_up_url"):
            message += f". Top up at {detail['top_up_url']}"
        return message
    if code == "RATE_LIMIT_EXCEEDED" and detail.get("violated_limit"):
        return f"Rate limit exceeded: {detail['violated_limit']}"
    return str(code) if code else f"HTTP {status}"


def _validation_detail(item: dict[str, Any]) -> dict[str, Any]:
    """Convert one FastAPI validation error to the platform's detail shape."""
    location = [str(part) for part in item.get("loc", []) if part not in ("body", "query")]
    return {"code": item.get("type"), "message": item.get("msg"), "target": ".".join(location)}


def _parse_platform_detail(detail: Any, status: int) -> dict[str, Any]:
    """Parse the platform gateway's ``{"detail": ...}`` envelope."""
    if isinstance(detail, str):
        return {"message": detail}
    if isinstance(detail, list):
        # FastAPI's own 422 body: {"detail": [{"loc": [...], "msg": ..., "type": ...}]}.
        return {
            "message": "Request validation failed",
            "details": [_validation_detail(item) for item in detail if isinstance(item, dict)],
        }
    if not isinstance(detail, dict):
        return {"message": f"HTTP {status}"}
    details = detail.get("details")
    return {
        "message": _detail_message(detail, status),
        "code": detail.get("error"),
        "details": details if isinstance(details, list) else None,
        "activity_id": detail.get("request_id"),
    }


def _parse_error_body(response: httpx.Response) -> dict[str, Any]:
    """Extract structured fields from an API error body.

    Handles the envelopes the Khaya API uses::

        {"detail": {"error": "...", "message": "...", "details": [...], "request_id": "..."}}
        {"statusCode": 500, "message": "...", "activityId": "..."}
        {"error": {"code": "...", "message": "...", "details": [...]}}

    The first is the platform gateway's; the other two come from the services
    behind it. Falls back to a truncated body snippet for non-JSON responses
    (e.g. the HTML pages a proxy emits when a backend is unavailable).
    """
    try:
        body = response.json()
    except ValueError:
        return {"message": _non_json_message(response)}

    if not isinstance(body, dict):
        return {"message": str(body)}

    if "detail" in body:
        return _parse_platform_detail(body["detail"], response.status_code)

    parsed: dict[str, Any] = {"activity_id": body.get("activityId")}

    error = body.get("error")
    if isinstance(error, dict):
        parsed["message"] = error.get("message") or f"HTTP {response.status_code}"
        parsed["code"] = error.get("code")
        details = error.get("details")
        parsed["details"] = details if isinstance(details, list) else None
        parsed["activity_id"] = parsed["activity_id"] or error.get("activityId")
    else:
        parsed["message"] = body.get("message") or f"HTTP {response.status_code}"
        parsed["code"] = body.get("code")

    return parsed


_STATUS_ERRORS: dict[int, type[APIError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    402: InsufficientCreditsError,
    403: PermissionDeniedError,
    404: NotFoundError,
    413: PayloadTooLargeError,
    415: UnsupportedMediaTypeError,
    422: BadRequestError,
}


def _seconds(value: str | None) -> float | None:
    """Parse a Retry-After in seconds. None for an HTTP-date or junk."""
    try:
        return max(float(value), 0.0) if value else None
    except ValueError:
        return None


def _build_http_exception(response: httpx.Response) -> APIError:
    """Map an HTTP error response to the appropriate APIError subclass."""
    status = response.status_code
    fields = _parse_error_body(response)
    message = fields.pop("message")
    # Errors raised by the gateway's middleware (413) carry no request ID in
    # the body, but the response headers still do.
    if not fields.get("activity_id"):
        fields["activity_id"] = response.headers.get("X-Khaya-Request-Id") or response.headers.get(
            "X-Correlation-ID"
        )

    if status == 429:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            message = f"{message} (Retry-After: {retry_after}s)"
        return RateLimitError(message, status, retry_after=_seconds(retry_after), **fields)

    if 500 <= status <= 599:
        return ServerError(message, status, **fields)

    return _STATUS_ERRORS.get(status, APIError)(message, status, **fields)


def decode_json(response: httpx.Response) -> Any:
    """Decode a successful response body as JSON.

    Raises:
        APIError: If the body is not valid JSON. Without this, a 2xx carrying
            an HTML or truncated body would surface a raw ``JSONDecodeError``,
            which callers cannot catch via the SDK exception hierarchy.
    """
    try:
        return response.json()
    except ValueError as e:
        content_type = response.headers.get("content-type", "unknown")
        snippet = " ".join(response.text.split())[:_MAX_SNIPPET_CHARS]
        raise APIError(
            f"Expected a JSON response but received {content_type!r}: {snippet}",
            response.status_code,
        ) from e


def _backoff_delay(attempt: int) -> float:
    """Exponential backoff with jitter, capped like Retry-After.

    Uncapped, ``retry_attempts=10`` sleeps for ~8.5 uninterruptible minutes.
    """
    return min(float(2**attempt) + random.uniform(0, 1), MAX_RETRY_AFTER_SECONDS)


def _retry_after_delay(response: httpx.Response | None) -> float | None:
    """Return the capped Retry-After delay, or None if absent/unparseable."""
    if response is None:
        return None
    # Retry-After may also be an HTTP-date; fall back to exponential backoff.
    delay = _seconds(response.headers.get("Retry-After"))
    if delay is None:
        return None
    if delay > MAX_RETRY_AFTER_SECONDS:
        logger.debug(
            "Retry-After of %.0fs exceeds cap; using %.0fs",
            delay,
            MAX_RETRY_AFTER_SECONDS,
        )
        return MAX_RETRY_AFTER_SECONDS
    return delay


def _connection_error(e: httpx.TransportError) -> APIConnectionError:
    # A connect or pool timeout that outlasted the retries. Nothing was sent.
    kind = APITimeoutError if isinstance(e, httpx.TimeoutException) else APIConnectionError
    return kind(f"Transport error: {e}", 0)


def _timeout_message(timeout: float, method: str) -> str:
    if method.upper() in _IDEMPOTENT_METHODS:
        return f"Request timed out after {timeout:g}s on every attempt. Raise Settings.timeout."
    return (
        f"Request timed out after {timeout:g}s and was not retried, because the "
        "API may still have processed and billed it. Raise Settings.timeout "
        "for long audio or text."
    )


class BaseApi:
    def __init__(self, config: Settings) -> None:
        self.config = config
        # Clients are created on first use so that a purely synchronous caller
        # never allocates an AsyncClient (and vice versa) — an unused client
        # would otherwise be left open when the context manager exits.
        self._sync_client: httpx.Client | None = None
        self._async_client: httpx.AsyncClient | None = None
        self._async_loop: asyncio.AbstractEventLoop | None = None

    @property
    def sync_client(self) -> httpx.Client:
        if self._sync_client is None:
            self._sync_client = httpx.Client(timeout=self.config.timeout)
        return self._sync_client

    @property
    def async_client(self) -> httpx.AsyncClient:
        # An AsyncClient's connections belong to the loop that opened them.
        # Each asyncio.run() starts a new loop, so a client kept across two of
        # them would fail with "Event loop is closed". The stale one cannot be
        # closed from here: its loop is gone.
        loop = asyncio.get_running_loop()
        if self._async_client is None or self._async_loop is not loop:
            self._async_client = httpx.AsyncClient(timeout=self.config.timeout)
            self._async_loop = loop
        return self._async_client

    # --- Context manager (sync) ---

    def __enter__(self) -> "BaseApi":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    # --- Context manager (async) ---

    async def __aenter__(self) -> "BaseApi":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    def close(self) -> None:
        """Close the synchronous client, if one was created.

        The next request opens a fresh one, so a closed instance stays usable.
        """
        if self._sync_client is not None:
            self._sync_client.close()
            self._sync_client = None
        if self._async_client is not None and not self._async_loop_is_closed():
            logger.warning(
                "close() cannot close the async HTTP client; "
                "use 'async with' or 'await aclose()' after async calls"
            )

    async def aclose(self) -> None:
        """Close both clients, if they were created."""
        client, self._async_client = self._async_client, None
        # Only the loop that opened the connections can close them.
        if client is not None and self._async_loop is asyncio.get_running_loop():
            await client.aclose()
        self._async_loop = None
        self.close()

    def _async_loop_is_closed(self) -> bool:
        return self._async_loop is None or self._async_loop.is_closed()

    def _prepare_headers(self) -> dict[str, str]:
        # No Content-Type here: httpx sets application/json for ``json=`` bodies,
        # and binary uploads must declare their own type.
        headers = {"Cache-Control": "no-cache", "User-Agent": _USER_AGENT}
        # Omitted rather than sent as an empty "Bearer " token.
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _sync_backoff(self, attempt: int, response: httpx.Response | None = None) -> None:
        delay = _retry_after_delay(response)
        if delay is not None:
            logger.debug("Respecting Retry-After header: sleeping %.1fs", delay)
            time.sleep(delay)
            return
        delay = _backoff_delay(attempt)
        logger.debug("Backing off %.1fs before next attempt", delay)
        time.sleep(delay)

    async def _async_backoff(self, attempt: int, response: httpx.Response | None = None) -> None:
        delay = _retry_after_delay(response)
        if delay is not None:
            logger.debug("Respecting Retry-After header: sleeping %.1fs", delay)
            await asyncio.sleep(delay)
            return
        delay = _backoff_delay(attempt)
        logger.debug("Backing off %.1fs before next attempt", delay)
        await asyncio.sleep(delay)

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Make a synchronous HTTP request with retry logic.

        Args:
            method: HTTP method ('GET', 'POST', etc.).
            url: The URL to request.
            **kwargs: Additional arguments forwarded to httpx. ``timeout``
                overrides ``Settings.timeout`` for this request.

        Returns:
            httpx.Response on success.

        Raises:
            BadRequestError: On 400 or 422.
            AuthenticationError: On 401.
            InsufficientCreditsError: On 402.
            PermissionDeniedError: On 403.
            NotFoundError: On 404.
            PayloadTooLargeError: On 413.
            UnsupportedMediaTypeError: On 415.
            RateLimitError: On 429 after all retries exhausted.
            ServerError: On 5xx after all retries exhausted.
            APITimeoutError: On a timeout.
            APIConnectionError: On other transport failures.
            APIError: On any other HTTP error.
        """
        return self._send(method, url, stream=False, **kwargs)

    def open_stream(self, method: str, url: str, **kwargs: Any) -> "ByteStream":
        """Send a request and return its body unread, once the headers arrive.

        Retries like `request` until a successful response starts. Nothing is
        retried after that: the caller reads the body from the stream and
        must close it.

        Raises:
            BadRequestError: On 400 or 422.
            AuthenticationError: On 401.
            InsufficientCreditsError: On 402.
            PermissionDeniedError: On 403.
            NotFoundError: On 404.
            PayloadTooLargeError: On 413.
            UnsupportedMediaTypeError: On 415.
            RateLimitError: On 429 after all retries exhausted.
            ServerError: On 5xx after all retries exhausted.
            APITimeoutError: On a timeout.
            APIConnectionError: On other transport failures.
            APIError: On any other HTTP error.
        """
        return ByteStream(self._send(method, url, stream=True, **kwargs))

    def _prepare(self, kwargs: dict[str, Any]) -> None:
        kwargs["headers"] = {**self._prepare_headers(), **(kwargs.get("headers") or {})}
        # httpx reads timeout=None as "wait forever", not "use the default".
        if kwargs.get("timeout") is None:
            kwargs.pop("timeout", None)

    def _send(self, method: str, url: str, *, stream: bool, **kwargs: Any) -> httpx.Response:
        self._prepare(kwargs)
        total = self.config.retry_attempts

        for attempt in range(total):
            try:
                logger.debug("HTTP %s %s (attempt %d/%d)", method, url, attempt + 1, total)
                client = self.sync_client
                response = client.send(client.build_request(method, url, **kwargs), stream=stream)

                if response.is_error:
                    if stream:
                        # The error body is needed for the message.
                        try:
                            response.read()
                        finally:
                            response.close()
                    if response.status_code in _RETRYABLE_STATUS_CODES and attempt < total - 1:
                        _log_retry(response, method, url, attempt, total)
                        self._sync_backoff(attempt, response)
                        continue
                    raise _build_http_exception(response)

                logger.debug("Response %d: %s %s", response.status_code, method, url)
                return response

            except APIError:
                raise
            except _AMBIGUOUS_TIMEOUTS as e:
                if method.upper() in _IDEMPOTENT_METHODS and attempt < total - 1:
                    _log_timeout_retry(method, url, attempt, total)
                    self._sync_backoff(attempt)
                    continue
                logger.warning("Timed out, not retrying: %s %s", method, url)
                timeout = kwargs.get("timeout", self.config.timeout)
                raise APITimeoutError(_timeout_message(timeout, method), 0) from e
            except httpx.TransportError as e:
                if attempt < total - 1:
                    _log_transport_retry(e, method, url, attempt, total)
                    self._sync_backoff(attempt)
                    continue
                logger.warning("Transport error on final attempt: %s %s — %s", method, url, e)
                raise _connection_error(e) from e

        raise APIError("Request failed after retries", 0)  # pragma: no cover

    async def arequest(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Make an asynchronous HTTP request with retry logic.

        Args:
            method: HTTP method ('GET', 'POST', etc.).
            url: The URL to request.
            **kwargs: Additional arguments forwarded to httpx. ``timeout``
                overrides ``Settings.timeout`` for this request.

        Returns:
            httpx.Response on success.

        Raises:
            BadRequestError: On 400 or 422.
            AuthenticationError: On 401.
            InsufficientCreditsError: On 402.
            PermissionDeniedError: On 403.
            NotFoundError: On 404.
            PayloadTooLargeError: On 413.
            UnsupportedMediaTypeError: On 415.
            RateLimitError: On 429 after all retries exhausted.
            ServerError: On 5xx after all retries exhausted.
            APITimeoutError: On a timeout.
            APIConnectionError: On other transport failures.
            APIError: On any other HTTP error.
        """
        return await self._asend(method, url, stream=False, **kwargs)

    async def aopen_stream(self, method: str, url: str, **kwargs: Any) -> "AsyncByteStream":
        """Async version of `open_stream`."""
        return AsyncByteStream(await self._asend(method, url, stream=True, **kwargs))

    async def _asend(self, method: str, url: str, *, stream: bool, **kwargs: Any) -> httpx.Response:
        self._prepare(kwargs)
        total = self.config.retry_attempts

        for attempt in range(total):
            try:
                logger.debug("HTTP %s %s (attempt %d/%d)", method, url, attempt + 1, total)
                client = self.async_client
                request = client.build_request(method, url, **kwargs)
                response = await client.send(request, stream=stream)

                if response.is_error:
                    if stream:
                        try:
                            await response.aread()
                        finally:
                            await response.aclose()
                    if response.status_code in _RETRYABLE_STATUS_CODES and attempt < total - 1:
                        _log_retry(response, method, url, attempt, total)
                        await self._async_backoff(attempt, response)
                        continue
                    raise _build_http_exception(response)

                logger.debug("Response %d: %s %s", response.status_code, method, url)
                return response

            except APIError:
                raise
            except _AMBIGUOUS_TIMEOUTS as e:
                if method.upper() in _IDEMPOTENT_METHODS and attempt < total - 1:
                    _log_timeout_retry(method, url, attempt, total)
                    await self._async_backoff(attempt)
                    continue
                logger.warning("Timed out, not retrying: %s %s", method, url)
                timeout = kwargs.get("timeout", self.config.timeout)
                raise APITimeoutError(_timeout_message(timeout, method), 0) from e
            except httpx.TransportError as e:
                if attempt < total - 1:
                    _log_transport_retry(e, method, url, attempt, total)
                    await self._async_backoff(attempt)
                    continue
                logger.warning("Transport error on final attempt: %s %s — %s", method, url, e)
                raise _connection_error(e) from e

        raise APIError("Request failed after retries", 0)  # pragma: no cover


def _log_retry(response: httpx.Response, method: str, url: str, attempt: int, total: int) -> None:
    logger.warning(
        "Received %d from %s %s — retrying (attempt %d/%d)",
        response.status_code,
        method,
        url,
        attempt + 1,
        total,
    )


def _log_timeout_retry(method: str, url: str, attempt: int, total: int) -> None:
    logger.warning("Timed out on %s %s — retrying (attempt %d/%d)", method, url, attempt + 1, total)


def _log_transport_retry(
    e: httpx.TransportError, method: str, url: str, attempt: int, total: int
) -> None:
    logger.warning(
        "Transport error on %s %s: %s — retrying (attempt %d/%d)",
        method,
        url,
        e,
        attempt + 1,
        total,
    )


def _interrupted(e: httpx.RequestError, received: int) -> APIConnectionError:
    # Never retried: the audio so far has been handed to the caller, and the
    # request has been billed.
    if isinstance(e, httpx.TimeoutException):
        return APITimeoutError(
            f"The stream timed out after {received} bytes, waiting for the next chunk. "
            "Raise timeout for slow responses.",
            0,
        )
    return APIConnectionError(f"The stream was interrupted after {received} bytes: {e}", 0)


class ByteStream:
    """A response body being received. Keeps httpx out of the services."""

    def __init__(self, response: httpx.Response) -> None:
        self._response = response
        self.headers: Mapping[str, str] = response.headers
        self.status_code = response.status_code

    def read(self) -> bytes:
        """Read the rest of the body."""
        return b"".join(self.iter_bytes())

    def iter_bytes(self) -> Iterator[bytes]:
        received = 0
        try:
            for chunk in self._response.iter_bytes():
                received += len(chunk)
                yield chunk
        except httpx.RequestError as e:
            raise _interrupted(e, received) from e
        logger.debug("Stream complete: %d bytes", received)

    def close(self) -> None:
        self._response.close()


class AsyncByteStream:
    """Async version of `ByteStream`."""

    def __init__(self, response: httpx.Response) -> None:
        self._response = response
        self.headers: Mapping[str, str] = response.headers
        self.status_code = response.status_code

    async def read(self) -> bytes:
        return b"".join([chunk async for chunk in self.iter_bytes()])

    async def iter_bytes(self) -> AsyncIterator[bytes]:
        received = 0
        try:
            async for chunk in self._response.aiter_bytes():
                received += len(chunk)
                yield chunk
        except httpx.RequestError as e:
            raise _interrupted(e, received) from e
        logger.debug("Stream complete: %d bytes", received)

    async def aclose(self) -> None:
        await self._response.aclose()
