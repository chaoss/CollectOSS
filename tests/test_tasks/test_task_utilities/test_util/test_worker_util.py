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

@pytest.mark.unit
def test_missing_unique_key_raises_clear_error():
    rows = [
        {"id": 1, "name": "one"},
        {"name": "missing id"},
    ]

    with pytest.raises(ValueError, match="id"):
        remove_duplicates_by_uniques(rows, ["id"])


@pytest.mark.unit
def test_empty_unique_key_list():
    rows = [
        {"id": 1},
        {"id": 2},
    ]

    # Choose and document one behavior:
    # - reject an empty unique-key list, or
    # - treat every row as having the same empty key.
    with pytest.raises(ValueError, match="unique"):
        remove_duplicates_by_uniques(rows, [])

@pytest.mark.unit
def test_does_not_mutate_input_rows():
    rows = [
        {"id": 1, "name": "one"},
        {"id": 1, "name": "duplicate"},
    ]
    original = [row.copy() for row in rows]

    remove_duplicates_by_uniques(rows, ["id"])

    assert rows == original