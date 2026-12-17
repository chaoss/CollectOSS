import logging
import pytest
import sqlalchemy as s

from collectoss.tasks.util.worker_util import remove_duplicates_by_uniques

logger = logging.getLogger(__name__)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("data", "natural_keys", "expected"),
    [
        pytest.param(
            [
                {
                    "cntrb_login": "great",
                    "gh_user_id": 230,
                    "gh_login": "boring",
                    "cntrb_id": "01003f7a-8511-0000-0000-000123000000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000000000000",
                },
                {
                    "cntrb_login": "cool_guy",
                    "gh_user_id": 230,
                    "gh_login": "lame_guy",
                    "cntrb_id": "01003f7a-8511-0000-0000-000123875000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000000000000",
                },
                {
                    "cntrb_login": "amazing",
                    "gh_user_id": 1700,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000000000000",
                },
                {
                    "cntrb_login": "cool_guy",
                    "gh_user_id": 230,
                    "gh_login": "lame_guy",
                    "cntrb_id": "01003f7a-8511-0000-0000-000123875000",
                },
                {
                    "cntrb_login": "great",
                    "gh_user_id": 230,
                    "gh_login": "boring",
                    "cntrb_id": "01003f7a-8511-0000-0000-000123000000",
                },
                {
                    "cntrb_login": "amazing",
                    "gh_user_id": 1700,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
            ],
            ["cntrb_id"],
            [
                {
                    "cntrb_login": "great",
                    "gh_user_id": 230,
                    "gh_login": "boring",
                    "cntrb_id": "01003f7a-8511-0000-0000-000123000000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000000000000",
                },
                {
                    "cntrb_login": "cool_guy",
                    "gh_user_id": 230,
                    "gh_login": "lame_guy",
                    "cntrb_id": "01003f7a-8511-0000-0000-000123875000",
                },
                {
                    "cntrb_login": "amazing",
                    "gh_user_id": 1700,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
            ],
            id="deduplicates-by-single-key",
        ),
        pytest.param(
            [
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
            ],
            ["cntrb_id", "gh_user_id"],
            [
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
            ],
            id="same-composite-key-keeps-first-row",
        ),
        pytest.param(
            [
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000000000000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123042000",
                },
            ],
            ["cntrb_id", "gh_user_id", "gh_login"],
            [
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "bob",
                    "cntrb_id": "01003f7a-8500-0000-0000-000000000000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123002000",
                },
                {
                    "cntrb_login": "Bob",
                    "gh_user_id": 4,
                    "gh_login": "hello",
                    "cntrb_id": "01003f7a-8500-0000-0000-000123042000",
                },
            ],
            id="different-composite-keys-are-kept",
        ),
    ],
)
def test_remove_duplicates_by_uniques(data, natural_keys, expected):
    assert remove_duplicates_by_uniques(data, natural_keys) == expected

    