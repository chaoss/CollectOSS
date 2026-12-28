import logging
from unittest.mock import patch

from collectoss.application.db.models import PullRequestLabel, PullRequestReviewer
from collectoss.tasks.github.pull_requests import core


def test_insert_pr_labels_passes_logger_to_bulk_insert():
    logger = logging.getLogger(__name__)
    labels = [{"pr_src_id": 1, "pull_request_id": 2}]

    with patch.object(core, "bulk_insert_dicts") as bulk_insert:
        core.insert_pr_labels(labels, logger)

    bulk_insert.assert_called_once_with(
        logger, labels, PullRequestLabel, ["pr_src_id", "pull_request_id"]
    )


def test_insert_pr_reviewers_passes_logger_to_bulk_insert():
    logger = logging.getLogger(__name__)
    reviewers = [{"pull_request_id": 2, "pr_reviewer_src_id": 3}]

    with patch.object(core, "bulk_insert_dicts") as bulk_insert:
        core.insert_pr_reviewers(reviewers, logger)

    bulk_insert.assert_called_once_with(
        logger, reviewers, PullRequestReviewer, ["pull_request_id", "pr_reviewer_src_id"]
    )
