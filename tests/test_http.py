from __future__ import annotations

import io
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from roadintel.adapters.http import (
    HttpRequestError,
    RetryableHttpRequestError,
    request_bytes,
)


class FakeHttpResponse(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}


class HttpClientTests(unittest.TestCase):
    def test_retries_transient_status_and_captures_success_metadata(self) -> None:
        url = "https://example.test/data"
        opener = Mock(
            side_effect=[
                HTTPError(url, 429, "Too Many Requests", {"Retry-After": "0"}, None),
                FakeHttpResponse(
                    b'{"ok":true}',
                    headers={
                        "Content-Type": "application/json",
                        "ETag": '"abc"',
                        "Set-Cookie": "not-retained",
                    },
                ),
            ]
        )
        sleeper = Mock()

        response = request_bytes(
            url,
            opener=opener,
            sleeper=sleeper,
            max_retries=1,
        )

        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, b'{"ok":true}')
        self.assertEqual(response.attempts, 2)
        self.assertEqual(response.headers["content-type"], "application/json")
        self.assertEqual(response.headers["etag"], '"abc"')
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(
            [attempt["outcome"] for attempt in response.attempt_history],
            ["retryable_http_status", "success"],
        )
        self.assertEqual(response.attempt_history[0]["http_status"], 429)
        sleeper.assert_called_once_with(0.0)

    def test_retries_truncated_content_length_then_fails_explicitly(self) -> None:
        opener = Mock(
            side_effect=[
                FakeHttpResponse(b"short", headers={"Content-Length": "10"}),
                FakeHttpResponse(b"short", headers={"Content-Length": "10"}),
            ]
        )

        with self.assertRaisesRegex(
            RetryableHttpRequestError,
            "Incomplete response",
        ):
            request_bytes(
                "https://example.test/data",
                opener=opener,
                sleeper=Mock(),
                max_retries=1,
            )

        self.assertEqual(opener.call_count, 2)

    def test_retries_transport_timeout_and_records_attempt_history(self) -> None:
        opener = Mock(
            side_effect=[
                TimeoutError("synthetic timeout"),
                FakeHttpResponse(b"ok"),
            ]
        )
        sleeper = Mock()

        response = request_bytes(
            "https://example.test/data",
            opener=opener,
            sleeper=sleeper,
            max_retries=1,
        )

        self.assertEqual(response.body, b"ok")
        self.assertEqual(response.attempts, 2)
        self.assertEqual(
            [attempt["outcome"] for attempt in response.attempt_history],
            ["transport_error", "success"],
        )
        sleeper.assert_called_once_with(1.0)

    def test_does_not_retry_permanent_http_errors(self) -> None:
        opener = Mock(
            side_effect=HTTPError(
                "https://example.test/missing",
                404,
                "Not Found",
                {},
                None,
            )
        )
        sleeper = Mock()

        with self.assertRaisesRegex(HttpRequestError, "HTTP 404"):
            request_bytes(
                "https://example.test/missing",
                opener=opener,
                sleeper=sleeper,
                max_retries=3,
            )

        self.assertEqual(opener.call_count, 1)
        sleeper.assert_not_called()


if __name__ == "__main__":
    unittest.main()
