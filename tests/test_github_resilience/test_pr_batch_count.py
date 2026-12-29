# SPDX-License-Identifier: MIT
"""A batch of pull requests that could not be stored must not be counted."""
from unittest.mock import Mock, patch

import pytest

from collectoss.tasks.github.pull_requests import tasks
from collectoss.tasks.github.pull_requests.tasks import (
    PullRequestInsertError,
    process_pull_requests,
)


def _pr_data(pr_dicts):
    pr_mapping_data = {
        pr["pr_url"]: {"labels": [], "assignees": [], "reviewers": [], "metadata": []}
        for pr in pr_dicts
    }
    return pr_dicts, pr_mapping_data, [], []


@pytest.mark.unit
def test_a_failed_batch_raises():
    db_session = Mock()
    db_session.insert_data.return_value = None
    pr_dicts = [{"pr_url": "https://github.com/owner/repo/pull/1"}]

    with (
        patch.object(tasks, "extract_data_from_pr_list", return_value=_pr_data(pr_dicts)),
        pytest.raises(PullRequestInsertError),
    ):
        process_pull_requests([{"number": 1}], "owner/repo", 1, Mock(), db_session)


@pytest.mark.unit
def test_a_saved_batch_does_not_raise():
    db_session = Mock()
    pr_dicts = [{"pr_url": "https://github.com/owner/repo/pull/1"}]
    db_session.insert_data.return_value = [{"pr_url": pr_dicts[0]["pr_url"], "pull_request_id": 7}]

    with patch.object(tasks, "extract_data_from_pr_list", return_value=_pr_data(pr_dicts)):
        process_pull_requests([{"number": 1}], "owner/repo", 1, Mock(), db_session)


@pytest.mark.unit
def test_nothing_to_insert_does_not_raise():
    db_session = Mock()
    db_session.insert_data.return_value = None

    with patch.object(tasks, "extract_data_from_pr_list", return_value=_pr_data([])):
        process_pull_requests([], "owner/repo", 1, Mock(), db_session)
