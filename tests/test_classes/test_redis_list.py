# SPDX-License-Identifier: MIT
from unittest.mock import Mock, call, patch

import pytest

from collectoss.tasks.util.redis_list import RedisList, instance_id


def build_redis_list(list_name="test_keys"):
    """Create a RedisList backed by a mocked Redis connection (no live Redis required)."""
    fake_redis = Mock()
    with patch(
        "collectoss.tasks.util.redis_list.get_redis_connection",
        return_value=fake_redis,
    ):
        redis_list = RedisList(list_name)
    return redis_list, fake_redis


@pytest.mark.unit
class TestRedisList:
    """Unit tests for RedisList operations used by the GitHub and GitLab API key handlers."""

    def test_init_prefixes_key_with_instance_id(self):
        """Prefixes the Redis key with instance_id so separate instances do not collide.

        If this fails, two CollectOSS instances sharing Redis could overwrite each other's keys.
        """
        redis_list, _ = build_redis_list("github_oauth_keys_list")

        assert redis_list.redis_list_key == f"{instance_id}_github_oauth_keys_list"

    def test_len_delegates_to_llen(self):
        """Returns the list length reported by Redis LLEN.

        If this fails, iteration and empty-cache checks could misreport cached API keys.
        """
        redis_list, fake_redis = build_redis_list()
        fake_redis.llen.return_value = 3

        assert len(redis_list) == 3
        fake_redis.llen.assert_called_once_with(redis_list.redis_list_key)

    @pytest.mark.parametrize(
        "raw_value,expected",
        [
            (None, None),
            ("42", 42),
            ("3.5", 3.5),
            ("ghp_example_token", "ghp_example_token"),
        ],
    )
    def test_getitem_coerces_values(self, raw_value, expected):
        """Returns None for missing items, coerces numeric strings, and leaves tokens as strings.

        If this fails, API key strings or numeric values could be corrupted when read from Redis.
        """
        redis_list, fake_redis = build_redis_list()
        fake_redis.lindex.return_value = raw_value

        value = redis_list[0]
        assert value == expected
        assert type(value) is type(expected)
        fake_redis.lindex.assert_called_once_with(redis_list.redis_list_key, 0)

    def test_iter_skips_none_entries(self):
        """Yields items in index order while skipping entries where Redis returns None.

        If this fails, list(redis_list) in the key handlers could yield None instead of keys.
        """
        redis_list, fake_redis = build_redis_list()
        fake_redis.llen.return_value = 3
        fake_redis.lindex.side_effect = ["token-1", None, "token-2"]

        assert list(redis_list) == ["token-1", "token-2"]
        assert fake_redis.lindex.call_args_list == [
            call(redis_list.redis_list_key, 0),
            call(redis_list.redis_list_key, 1),
            call(redis_list.redis_list_key, 2),
        ]

    def test_setitem_updates_existing_list_with_lset(self):
        """Uses LSET when the Redis key already exists.

        If this fails, assigning by index could append a duplicate instead of replacing the element.
        """
        redis_list, fake_redis = build_redis_list()
        fake_redis.exists.return_value = True

        redis_list[1] = "new-token"

        fake_redis.exists.assert_called_once_with(redis_list.redis_list_key)
        fake_redis.lset.assert_called_once_with(redis_list.redis_list_key, 1, "new-token")
        fake_redis.rpush.assert_not_called()

    def test_setitem_creates_missing_list_with_rpush(self):
        """Uses RPUSH when the Redis key does not yet exist.

        If this fails, setting an element on an empty cache would raise a Redis no-such-key error.
        """
        redis_list, fake_redis = build_redis_list()
        fake_redis.exists.return_value = False

        redis_list[0] = "first-token"

        fake_redis.exists.assert_called_once_with(redis_list.redis_list_key)
        fake_redis.rpush.assert_called_once_with(redis_list.redis_list_key, "first-token")
        fake_redis.lset.assert_not_called()

    def test_append_pushes_to_tail(self):
        """Appends a value using RPUSH."""
        redis_list, fake_redis = build_redis_list()

        redis_list.append("tok")

        fake_redis.rpush.assert_called_once_with(redis_list.redis_list_key, "tok")

    def test_extend_pushes_non_empty_values(self):
        """Pushes all values in one RPUSH call when given a non-empty sequence.

        If this fails, valid API keys will not be cached in Redis.
        """
        redis_list, fake_redis = build_redis_list()

        redis_list.extend(["tok1", "tok2"])

        fake_redis.rpush.assert_called_once_with(redis_list.redis_list_key, "tok1", "tok2")

    def test_extend_skips_empty_values(self):
        """Does not call RPUSH when given an empty iterable.

        If this fails, redis-py raises DataError on RPUSH with no values.
        """
        redis_list, fake_redis = build_redis_list()

        redis_list.extend([])

        fake_redis.rpush.assert_not_called()

    def test_insert_places_value_after_previous_element(self):
        """Inserts a value after index - 1 using LINDEX and LINSERT."""
        redis_list, fake_redis = build_redis_list()
        fake_redis.lindex.return_value = "tok1"

        redis_list.insert(1, "tok_mid")

        fake_redis.lindex.assert_called_once_with(redis_list.redis_list_key, 0)
        fake_redis.linsert.assert_called_once_with(
            redis_list.redis_list_key,
            "after",
            "tok1",
            "tok_mid",
        )

    def test_remove_deletes_all_matching_values(self):
        """Calls LREM with count=0 so all matching entries are removed."""
        redis_list, fake_redis = build_redis_list()

        redis_list.remove("bad-tok")

        fake_redis.lrem.assert_called_once_with(redis_list.redis_list_key, 0, "bad-tok")

    def test_clear_deletes_redis_key(self):
        """Deletes the entire Redis key so stale cached API keys are dropped.

        If this fails, expired or revoked keys could remain cached across refreshes.
        """
        redis_list, fake_redis = build_redis_list()

        redis_list.clear()

        fake_redis.delete.assert_called_once_with(redis_list.redis_list_key)

    def test_delitem_returns_none(self):
        """Deletes the element at index and returns None.

        Regression test for #645 where a leftover uncommented `return True`
        caused __delitem__ to return True instead of None.
        """
        redis_list, fake_redis = build_redis_list()
        fake_redis.lpop.return_value = ["a", "b"]

        result = redis_list.__delitem__(1)

        assert result is None
        fake_redis.lpop.assert_called_once_with(redis_list.redis_list_key, 2)
        fake_redis.lpush.assert_called_once_with(redis_list.redis_list_key, "a")
