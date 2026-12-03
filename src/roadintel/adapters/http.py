"""Small retrying HTTP client shared by source adapters."""

from __future__ import annotations

import math
import socket
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


RETRYABLE_STATUSES = {206, 408, 425, 429, 500, 502, 503, 504}
RETAINED_RESPONSE_HEADERS = {
    "cache-control",
    "content-length",
    "content-type",
    "date",
    "etag",
    "last-modified",
    "retry-after",
    "server",
    "vary",
    "x-request-id",
}
MAX_RESPONSE_BYTES = 50 * 1024 * 1024
MAX_RETRIES = 5


class HttpRequestError(OSError):
    """Raised when an HTTP request fails after the configured retries."""


class RetryableHttpRequestError(HttpRequestError):
    """Raised when transient HTTP failures exhaust the adapter retries."""


@dataclass(frozen=True)
class HttpResponse:
    url: str
    status: int
    headers: dict[str, str]
    body: bytes
    retrieved_at_utc: str
    attempts: int
    attempt_history: list[dict[str, Any]]


def _selected_headers(headers: object) -> dict[str, str]:
    if headers is None or not hasattr(headers, "items"):
        return {}
    return {
        str(key).lower(): str(value)
        for key, value in headers.items()
        if str(key).lower() in RETAINED_RESPONSE_HEADERS
    }


def _retry_delay(headers: Mapping[str, str], failed_attempt: int) -> float:
    retry_after = headers.get("retry-after")
    if retry_after:
        try:
            return min(60.0, max(0.0, float(retry_after)))
        except ValueError:
            try:
                retry_time = parsedate_to_datetime(retry_after)
                if retry_time.tzinfo is None:
                    retry_time = retry_time.replace(tzinfo=timezone.utc)
                seconds = (retry_time - datetime.now(timezone.utc)).total_seconds()
                return min(60.0, max(0.0, seconds))
            except (TypeError, ValueError, OverflowError):
                pass
    return min(30.0, float(2 ** (failed_attempt - 1)))


def request_bytes(
    url: str,
    *,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 30.0,
    max_retries: int = 3,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    opener: Callable[..., object] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> HttpResponse:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a finite number greater than zero")
    if not 0 <= max_retries <= MAX_RETRIES:
        raise ValueError(f"max_retries must be between zero and {MAX_RETRIES}")
    if max_response_bytes <= 0:
        raise ValueError("max_response_bytes must be greater than zero")

    open_request = opener or urlopen
    sleep = sleeper or time.sleep
    last_error: BaseException | None = None
    attempt_history: list[dict[str, Any]] = []

    for attempt in range(1, max_retries + 2):
        request = Request(url, data=data, headers=dict(headers or {}), method=method)
        status: int | None = None
        response_headers: dict[str, str] = {}
        try:
            with open_request(request, timeout=timeout) as response:
                status = getattr(response, "status", None)
                if status is None:
                    getcode = getattr(response, "getcode", None)
                    status = getcode() if getcode is not None else 200
                response_headers = _selected_headers(
                    getattr(response, "headers", None)
                )
                content_length = response_headers.get("content-length")
                if content_length is not None:
                    try:
                        declared_length = int(content_length)
                    except ValueError:
                        raise HttpRequestError(
                            f"Invalid Content-Length from {url}: {content_length}"
                        )
                    if declared_length > max_response_bytes:
                        raise HttpRequestError(
                            f"Response from {url} exceeds the "
                            f"{max_response_bytes}-byte size limit"
                        )
                if status != 200:
                    if status in RETRYABLE_STATUSES:
                        last_error = HttpRequestError(
                            f"HTTP {status} from {url}"
                        )
                        attempt_history.append(
                            {
                                "attempt": attempt,
                                "outcome": "retryable_http_status",
                                "http_status": status,
                                "response_headers": response_headers,
                            }
                        )
                    else:
                        raise HttpRequestError(f"HTTP {status} from {url}")
                else:
                    body = response.read(max_response_bytes + 1)
                    if len(body) > max_response_bytes:
                        raise HttpRequestError(
                            f"Response from {url} exceeds the "
                            f"{max_response_bytes}-byte size limit"
                        )
                    if content_length is not None and len(body) != int(content_length):
                        last_error = HttpRequestError(
                            f"Incomplete response from {url}: expected "
                            f"{content_length} bytes, received {len(body)}"
                        )
                        attempt_history.append(
                            {
                                "attempt": attempt,
                                "outcome": "incomplete_response",
                                "response_headers": response_headers,
                            }
                        )
                    else:
                        attempt_history.append(
                            {
                                "attempt": attempt,
                                "outcome": "success",
                                "http_status": int(status),
                                "response_headers": response_headers,
                            }
                        )
                        return HttpResponse(
                            url=url,
                            status=int(status),
                            headers=response_headers,
                            body=body,
                            retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
                            attempts=attempt,
                            attempt_history=attempt_history,
                        )
        except HTTPError as error:
            status = error.code
            response_headers = _selected_headers(error.headers)
            if status not in RETRYABLE_STATUSES:
                raise HttpRequestError(f"HTTP {status} from {url}") from error
            last_error = error
            attempt_history.append(
                {
                    "attempt": attempt,
                    "outcome": "retryable_http_status",
                    "http_status": status,
                    "response_headers": response_headers,
                }
            )
        except (URLError, TimeoutError, socket.timeout, IncompleteRead) as error:
            last_error = error
            attempt_history.append(
                {
                    "attempt": attempt,
                    "outcome": "transport_error",
                    "error": str(error),
                }
            )
        except OSError as error:
            if isinstance(error, HttpRequestError):
                raise
            last_error = error
            attempt_history.append(
                {
                    "attempt": attempt,
                    "outcome": "transport_error",
                    "error": str(error),
                }
            )

        if attempt <= max_retries:
            delay = _retry_delay(response_headers, attempt)
            attempt_history[-1]["retry_delay_seconds"] = delay
            sleep(delay)
            continue

        status_message = f"HTTP {status}" if status is not None else "transport error"
        detail = str(last_error) if last_error is not None else "unknown error"
        raise RetryableHttpRequestError(
            f"Request to {url} failed after {attempt} attempt(s) "
            f"({status_message}): {detail}"
        ) from last_error

    raise HttpRequestError(f"Request to {url} failed without an HTTP response")
