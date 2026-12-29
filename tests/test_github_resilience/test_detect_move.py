# SPDX-License-Identifier: MIT
"""Repo-move detection must keep repo_git/repo_name lowercase (#629).

Repos are loaded lowercase (Repo.insert_github_repo lowercases the URL), so
notebooks and queries match on lowercase repo_git. GitHub's redirect target
reports the canonical-case full_name, and detect_move used to write that
straight to the repo row, leaving a moved repo capitalized in the DB.
"""
import logging
from unittest.mock import Mock

import pytest

from collectoss.tasks.github.detect_move import core as detect_move
from collectoss.tasks.github.detect_move.core import (
    RepoMovedException, ping_github_for_repo_move,
)

logger = logging.getLogger(__name__)


def _moved_repo_responses(full_name):
    """301 from the old location, then the redirect target's repo payload."""
    redirect = Mock(status_code=301)
    redirect.headers = {"location": "https://api.github.com/repositories/1"}
    target = Mock(status_code=200)
    target.json = lambda: {"full_name": full_name}
    return [redirect, target]


@pytest.mark.unit
@pytest.mark.parametrize("full_name, expected_git, expected_name", [
    ("NVIDIA-NeMo/Guardrails", "https://github.com/nvidia-nemo/guardrails", "guardrails"),
    ("chaoss/CollectOSS", "https://github.com/chaoss/collectoss", "collectoss"),
])
def test_moved_repo_is_stored_lowercase(monkeypatch, full_name, expected_git, expected_name):
    """Failure means a moved repo is written back with GitHub's canonical
    capitalization, so lowercase repo_git lookups stop matching it."""
    monkeypatch.setattr(
        detect_move, "hit_api",
        Mock(side_effect=_moved_repo_responses(full_name)),
    )
    captured = {}

    def fake_update(repo, new_dict, logger):
        captured.update(new_dict)
        return new_dict["repo_git"]

    monkeypatch.setattr(detect_move, "update_repo_with_dict", fake_update)

    repo = Mock(repo_git="https://github.com/old-owner/old-repo", description="")

    with pytest.raises(RepoMovedException) as excinfo:
        ping_github_for_repo_move(Mock(), Mock(), repo, logger)

    assert captured["repo_git"] == expected_git
    assert captured["repo_name"] == expected_name
    assert excinfo.value.new_url == expected_git
