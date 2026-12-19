# SPDX-License-Identifier: MIT
from unittest.mock import Mock, patch

import httpx
import pytest

from collectoss.tasks.github.util.github_paginator import (
    GithubApiResult,
    hit_api,
    process_dict_response,
)


TEST_URL = "https://api.github.com/repos/chaoss/CollectOSS"


def make_response(status_code=200, headers=None, url=TEST_URL):
    """Build an httpx.Response attached to a request so response.url is populated."""
    request = httpx.Request("GET", url)
    return httpx.Response(status_code, headers=headers or {}, request=request)


@pytest.mark.unit
class TestHitApi:
    """Unit tests for hit_api retry/backoff handling without live network calls."""

    def test_returns_response_on_success(self):
        """Returns the httpx.Response and forwards request options on a successful call.

        If this fails, callers receive the wrong response or drop auth/timeout/redirect settings.
        """
        logger = Mock()
        key_manager = Mock()
        expected_response = make_response(200)

        with patch("collectoss.tasks.github.util.github_paginator.httpx.Client") as mock_client_cls, \
             patch("collectoss.tasks.github.util.github_paginator.time.sleep") as mock_sleep:
            mock_client = mock_client_cls.return_value.__enter__.return_value
            mock_client.request.return_value = expected_response

            result = hit_api(
                key_manager,
                TEST_URL,
                logger,
                timeout=12.4,
                method="HEAD",
                follow_redirects=False,
            )

        assert result is expected_response
        mock_client.request.assert_called_once_with(
            method="HEAD",
            url=TEST_URL,
            auth=key_manager,
            timeout=12.4,
            follow_redirects=False,
        )
        mock_sleep.assert_not_called()

    @pytest.mark.parametrize(
        "exc,expected_sleep",
        [
            (TimeoutError("timed out"), 10),
            (httpx.TimeoutException("read timeout"), 10),
            (httpx.NetworkError("connection reset"), 10),
            (httpx.ProtocolError("bad protocol"), 15),
        ],
    )
    def test_returns_none_and_sleeps_on_transport_errors(self, exc, expected_sleep):
        """Logs, sleeps for the expected backoff, and returns None on transport failures.

        If this fails, transient timeouts or network errors may crash tasks or retry without backoff.
        """
        logger = Mock()

        with patch("collectoss.tasks.github.util.github_paginator.httpx.Client") as mock_client_cls, \
             patch("collectoss.tasks.github.util.github_paginator.time.sleep") as mock_sleep:
            mock_client = mock_client_cls.return_value.__enter__.return_value
            mock_client.request.side_effect = exc

            result = hit_api(Mock(), TEST_URL, logger, timeout=10)

        assert result is None
        mock_sleep.assert_called_once_with(expected_sleep)
        logger.info.assert_called_once()


@pytest.mark.unit
class TestProcessDictResponse:
    """Unit tests for process_dict_response status classification and rate-limit waits."""

    def test_success_when_no_message_or_errors(self):
        """Returns SUCCESS when a response dict contains neither 'message' nor 'errors'."""
        logger = Mock()
        result = process_dict_response(logger, make_response(), {"data": {"ok": True}})

        assert result == GithubApiResult.SUCCESS

    def test_not_found_message(self):
        """Maps REST 'Not Found' payloads to REPO_NOT_FOUND and logs the endpoint URL.

        If this fails, missing or renamed repositories may be retried indefinitely.
        """
        logger = Mock()
        result = process_dict_response(logger, make_response(404), {"message": "Not Found"})

        assert result == GithubApiResult.REPO_NOT_FOUND
        logger.error.assert_called_once()
        assert TEST_URL in logger.error.call_args[0][0]

    def test_secondary_rate_limit_sleeps_retry_after(self):
        """Sleeps for Retry-After seconds and returns SECONDARY_RATE_LIMIT.

        If this fails, GitHub secondary rate-limit throttling will not be respected.
        """
        logger = Mock()
        response = make_response(403, headers={"Retry-After": "30"})
        payload = {
            "message": (
                "You have exceeded a secondary rate limit. "
                "Please wait a few minutes before you try again."
            )
        }

        with patch("collectoss.tasks.github.util.github_paginator.time.sleep") as mock_sleep:
            result = process_dict_response(logger, response, payload)

        assert result == GithubApiResult.SECONDARY_RATE_LIMIT
        mock_sleep.assert_called_once_with(30)
        logger.info.assert_called_once()

    @pytest.mark.parametrize(
        "reset_offset,expected_sleep,expect_error_log",
        [
            (42, 42, False),
            (-10, 0, True),
        ],
    )
    def test_primary_rate_limit_wait_and_clamp(self, reset_offset, expected_sleep, expect_error_log):
        """Sleeps until X-RateLimit-Reset and clamps negative wait durations to zero.

        If this fails, tasks could either skip waiting on rate limits or pass a negative
        duration to time.sleep (raising ValueError).
        """
        logger = Mock()
        now = 1_700_000_000
        response = make_response(403, headers={"X-RateLimit-Reset": str(now + reset_offset)})
        payload = {"message": "API rate limit exceeded for user ID 12345."}

        with patch("collectoss.tasks.github.util.github_paginator.time.time", return_value=now), \
             patch("collectoss.tasks.github.util.github_paginator.time.sleep") as mock_sleep:
            result = process_dict_response(logger, response, payload)

        assert result == GithubApiResult.RATE_LIMIT_EXCEEDED
        mock_sleep.assert_called_once_with(expected_sleep)
        assert logger.error.called is expect_error_log

    def test_abuse_mechanism_triggered_sleeps_retry_after(self):
        """Sleeps for Retry-After seconds and returns ABUSE_MECHANISM_TRIGGERED."""
        logger = Mock()
        response = make_response(403, headers={"Retry-After": "60"})
        payload = {"message": "You have triggered an abuse detection mechanism."}

        with patch("collectoss.tasks.github.util.github_paginator.time.sleep") as mock_sleep:
            result = process_dict_response(logger, response, payload)

        assert result == GithubApiResult.ABUSE_MECHANISM_TRIGGERED
        mock_sleep.assert_called_once_with(60)
        logger.info.assert_called_once()

    def test_bad_credentials(self):
        """Maps 'Bad credentials' responses to BAD_CREDENTIALS and logs an error.

        If this fails, invalid or revoked tokens will not be classified properly.
        """
        logger = Mock()
        result = process_dict_response(logger, make_response(401), {"message": "Bad credentials"})

        assert result == GithubApiResult.BAD_CREDENTIALS
        logger.error.assert_called_once()

    @pytest.mark.parametrize(
        "reset_offset,expected_sleep,expect_error_log",
        [
            (25, 25, False),
            (-5, 0, True),
        ],
    )
    def test_graphql_rate_limit_error_wait_and_clamp(self, reset_offset, expected_sleep, expect_error_log):
        """Handles GraphQL errors containing primary rate-limit messages and clamps past resets."""
        logger = Mock()
        now = 1_700_000_000
        response = make_response(200, headers={"X-RateLimit-Reset": str(now + reset_offset)})
        payload = {"errors": [{"message": "API rate limit exceeded for user ID 12345."}]}

        with patch("collectoss.tasks.github.util.github_paginator.time.time", return_value=now), \
             patch("collectoss.tasks.github.util.github_paginator.time.sleep") as mock_sleep:
            result = process_dict_response(logger, response, payload)

        assert result == GithubApiResult.RATE_LIMIT_EXCEEDED
        mock_sleep.assert_called_once_with(expected_sleep)
        assert logger.error.called is expect_error_log

    def test_graphql_not_found_error(self):
        """Maps GraphQL errors with type containing NOT_FOUND to REPO_NOT_FOUND."""
        logger = Mock()
        payload = {"errors": [{"type": "NOT_FOUND", "message": "Could not resolve to a Repository."}]}

        result = process_dict_response(logger, make_response(200), payload)

        assert result == GithubApiResult.REPO_NOT_FOUND

    @pytest.mark.parametrize(
        "payload",
        [
            {"message": "Some unexpected GitHub error"},
            {"errors": [{"type": "INTERNAL", "message": "Something went wrong"}]},
        ],
    )
    def test_unknown_payload_returns_new_result(self, payload):
        """Returns NEW_RESULT for unrecognized REST messages or GraphQL errors.

        If this fails, unknown API error shapes may be misclassified as success.
        """
        logger = Mock()
        result = process_dict_response(logger, make_response(500), payload)

        assert result == GithubApiResult.NEW_RESULT
