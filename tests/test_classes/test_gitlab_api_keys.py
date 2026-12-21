# SPDX-License-Identifier: MIT
from unittest.mock import Mock, patch

import pytest

from collectoss.tasks.gitlab.gitlab_api_key_handler import GitlabApiKeyHandler


GITLAB_WHITESPACE_API_KEYS = ["", "    ", "\t\n"]
GITLAB_NONE_API_KEY = None
GITLAB_VALID_API_KEY = "glpat-1234567890abcdef1234"
GITLAB_VALID_DB_API_KEY = "glpat-abcdef12345678901234"


def build_handler(config_key, db_keys):
    """Instantiate GitlabApiKeyHandler with mocked Redis, config, DB, and HTTP probe."""
    logger = Mock()

    with patch("collectoss.tasks.gitlab.gitlab_api_key_handler.RedisList") as mock_redis_list, \
         patch.object(GitlabApiKeyHandler, "get_config_key", return_value=config_key), \
         patch.object(GitlabApiKeyHandler, "get_api_keys_from_database", return_value=db_keys), \
         patch.object(GitlabApiKeyHandler, "is_bad_api_key", return_value=False) as mock_is_bad_api_key:
        handler = GitlabApiKeyHandler(logger)

    return handler, mock_is_bad_api_key, logger, mock_redis_list.return_value


@pytest.mark.unit
class TestGitlabConfigKeys:
    """Verify configured GitLab API keys are stripped and empty keys are ignored."""

    @pytest.mark.parametrize("whitespace_key", GITLAB_WHITESPACE_API_KEYS)
    def test_whitespace_config_key_with_no_db_keys(self, whitespace_key):
        """Empty or whitespace-only config keys must not be probed or cached in Redis.

        If this fails, an empty key may be sent as `Authorization: Bearer `,
        causing httpx.LocalProtocolError during startup.
        """
        handler, mock_is_bad_api_key, logger, redis_key_list = build_handler(whitespace_key, [])

        assert handler.keys == []
        assert mock_is_bad_api_key.call_count == 0
        # With no keys left, get_api_keys returns before touching Redis.
        redis_key_list.clear.assert_not_called()
        redis_key_list.extend.assert_not_called()
        logger.warning.assert_called_once()

    def test_none_config_key_with_no_db_keys(self):
        """Unset (None) config keys should be skipped silently with no warning."""
        handler, mock_is_bad_api_key, logger, redis_key_list = build_handler(GITLAB_NONE_API_KEY, [])

        assert handler.keys == []
        assert mock_is_bad_api_key.call_count == 0
        redis_key_list.clear.assert_not_called()
        redis_key_list.extend.assert_not_called()
        logger.warning.assert_not_called()

    def test_valid_config_key_with_no_db_keys(self):
        """A valid configured GitLab API key should be probed and cached without warnings."""
        handler, mock_is_bad_api_key, logger, redis_key_list = build_handler(GITLAB_VALID_API_KEY, [])

        assert handler.keys == [GITLAB_VALID_API_KEY]
        assert mock_is_bad_api_key.call_count == 1
        redis_key_list.extend.assert_called_once_with([GITLAB_VALID_API_KEY])
        logger.warning.assert_not_called()

    def test_padded_config_key_is_stripped(self):
        """Leading and trailing whitespace around a valid config key should be stripped and warned.

        If this fails, padded keys may fail header validation or miss DB deduplication.
        """
        handler, mock_is_bad_api_key, logger, redis_key_list = build_handler(f" {GITLAB_VALID_API_KEY}\n", [])

        assert handler.keys == [GITLAB_VALID_API_KEY]
        assert mock_is_bad_api_key.call_count == 1
        redis_key_list.extend.assert_called_once_with([GITLAB_VALID_API_KEY])
        logger.warning.assert_called_once()

    @pytest.mark.parametrize("whitespace_key", GITLAB_WHITESPACE_API_KEYS)
    def test_whitespace_config_key_with_db_keys(self, whitespace_key):
        """Empty or whitespace-only config keys should warn without discarding valid DB keys."""
        expected_keys = [GITLAB_VALID_DB_API_KEY]
        # get_api_keys appends to the returned list, so pass a copy.
        handler, mock_is_bad_api_key, logger, redis_key_list = build_handler(whitespace_key, list(expected_keys))

        assert handler.keys == expected_keys
        assert mock_is_bad_api_key.call_count == 1
        redis_key_list.extend.assert_called_once_with(expected_keys)
        logger.warning.assert_called_once()
