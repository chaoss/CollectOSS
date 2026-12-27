# SPDX-License-Identifier: MIT
"""A batch of pull requests that could not be stored must not be counted."""
from unittest.mock import Mock, patch

import pytest

from collectoss.tasks.github.pull_requests import tasks
from collectoss.tasks.github.pull_requests.tasks import (
    process_pull_request_batches,
    process_pull_requests,
)


@pytest.mark.unit
def test_every_stored_batch_is_counted():
    prs = [{"number": n} for n in range(5)]
    batches = []

    def store(batch):
        batches.append(list(batch))
        return True

    assert process_pull_request_batches(prs, 2, store, Mock()) == 5
    assert [len(batch) for batch in batches] == [2, 2, 1]


@pytest.mark.unit
def test_a_failed_batch_is_not_counted():
    prs = [{"number": n} for n in range(5)]
    results = iter([True, False, True])
    logger = Mock()

    count = process_pull_request_batches(prs, 2, lambda batch: next(results), logger)

    assert count == 3, "the second batch of 2 failed, so only 2 + 1 pull requests count"
    logger.warning.assert_called_once()


@pytest.mark.unit
def test_a_failed_leftover_batch_is_not_counted():
    prs = [{"number": n} for n in range(3)]
    results = iter([True, False])

    assert process_pull_request_batches(prs, 2, lambda batch: next(results), Mock()) == 2


@pytest.mark.unit
def test_no_pull_requests_count_zero():
    store = Mock(return_value=True)

    assert process_pull_request_batches([], 2, store, Mock()) == 0
    store.assert_not_called()


def _pr_data(pr_dicts):
    pr_mapping_data = {
        pr["pr_url"]: {"labels": [], "assignees": [], "reviewers": [], "metadata": []}
        for pr in pr_dicts
    }
    return pr_dicts, pr_mapping_data, [], []


@pytest.mark.unit
def test_process_pull_requests_reports_a_failed_insert():
    db_session = Mock()
    db_session.insert_data.return_value = None
    pr_dicts = [{"pr_url": "https://github.com/owner/repo/pull/1"}]

    with patch.object(tasks, "extract_data_from_pr_list", return_value=_pr_data(pr_dicts)):
        stored = process_pull_requests([{"number": 1}], "owner/repo", 1, Mock(), db_session)

    assert stored is False


@pytest.mark.unit
def test_process_pull_requests_reports_a_successful_insert():
    db_session = Mock()
    pr_dicts = [{"pr_url": "https://github.com/owner/repo/pull/1"}]
    db_session.insert_data.return_value = [{"pr_url": pr_dicts[0]["pr_url"], "pull_request_id": 7}]

    with patch.object(tasks, "extract_data_from_pr_list", return_value=_pr_data(pr_dicts)):
        stored = process_pull_requests([{"number": 1}], "owner/repo", 1, Mock(), db_session)

    assert stored is True


@pytest.mark.unit
def test_process_pull_requests_with_nothing_to_insert_is_not_a_failure():
    db_session = Mock()
    db_session.insert_data.return_value = None

    with patch.object(tasks, "extract_data_from_pr_list", return_value=_pr_data([])):
        stored = process_pull_requests([], "owner/repo", 1, Mock(), db_session)

    assert stored is True
