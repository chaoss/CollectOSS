# SPDX-License-Identifier: MIT
"""Repo-move detection against the fake GitHub API (#629, split from #679).

Uses the fake_github infrastructure from #675: the "repo_moved" scenario
answers the old location with a 301 to the repo's API URL, whose payload
reports the canonical-case full_name, like the real GitHub API.
"""
import logging
from unittest.mock import Mock

import pytest

from collectoss.tasks.github.detect_move import core as detect_move
from collectoss.tasks.github.detect_move.core import (
    RepoGoneException, RepoMovedException, ping_github_for_repo_move,
)

logger = logging.getLogger(__name__)


@pytest.fixture
def captured_update(monkeypatch):
    """Capture the dict detect_move would write to the repo row."""
    captured = {}

    def fake_update(repo, new_dict, logger):
        captured.update(new_dict)
        return new_dict["repo_git"]

    monkeypatch.setattr(detect_move, "update_repo_with_dict", fake_update)
    return captured


def _repo():
    return Mock(
        repo_git="https://github.com/old-owner/old-repo",
        repo_id=1,
        description="",
    )


@pytest.mark.unit
def test_moved_repo_raises_with_new_url(fake_github, captured_update):
    """Failure means a moved repo is not detected/updated at all."""
    gh = fake_github("repo_moved")
    gh.respond(r"^/repositories/1$", 200, {"full_name": "chaoss/collectoss"})

    with pytest.raises(RepoMovedException) as excinfo:
        ping_github_for_repo_move(Mock(), None, _repo(), logger)

    assert captured_update["repo_git"] == "https://github.com/chaoss/collectoss"
    assert captured_update["repo_name"] == "collectoss"
    assert excinfo.value.new_url == "https://github.com/chaoss/collectoss"
    assert gh.requests == [
        ("GET", "/repos/old-owner/old-repo"),
        ("GET", "/repositories/1"),
    ]


@pytest.mark.unit
@pytest.mark.xfail(
    strict=True,
    reason="lowercasing fix is in #679, not in this PR's #675 base yet; "
           "remove this marker once #679 lands and this is rebased",
)
def test_moved_repo_is_stored_lowercase(fake_github, captured_update):
    """Failure means a moved repo is written back with GitHub's canonical
    capitalization, so lowercase repo_git lookups stop matching it."""
    fake_github("repo_moved")

    with pytest.raises(RepoMovedException) as excinfo:
        ping_github_for_repo_move(Mock(), None, _repo(), logger)

    assert captured_update["repo_git"] == \
        "https://github.com/nvidia-nemo/guardrails"
    assert captured_update["repo_name"] == "guardrails"
    assert excinfo.value.new_url == \
        "https://github.com/nvidia-nemo/guardrails"


@pytest.mark.unit
def test_missing_redirect_location_raises(fake_github, captured_update):
    """Failure means a 301 without Location is silently treated as no move."""
    gh = fake_github("repo_moved")
    gh.respond(r"^/repos/old-owner/old-repo$", 301,
               {"message": "Moved Permanently"})

    with pytest.raises(Exception, match="redirect location is not present"):
        ping_github_for_repo_move(Mock(), None, _repo(), logger)

    assert captured_update == {}


@pytest.mark.unit
def test_redirect_target_without_full_name_raises(fake_github, captured_update):
    """Failure means an unresolvable redirect target updates the repo row."""
    gh = fake_github("repo_moved")
    gh.respond(r"^/repositories/1$", 200, {"message": "Not Found"})

    with pytest.raises(Exception, match="Could not resolve owner/repo"):
        ping_github_for_repo_move(Mock(), None, _repo(), logger)

    assert captured_update == {}


@pytest.mark.unit
def test_repo_not_moved_returns_none(fake_github, captured_update):
    """Failure means a repo that has not moved gets rewritten anyway."""
    gh = fake_github("repo_moved")
    gh.respond(r"^/repos/old-owner/old-repo$", 200,
               {"full_name": "old-owner/old-repo"})

    assert ping_github_for_repo_move(Mock(), None, _repo(), logger) is None
    assert captured_update == {}


@pytest.mark.unit
def test_repo_gone_raises(fake_github, captured_update, monkeypatch):
    """Failure means a deleted repo is not marked gone/ignored."""
    gh = fake_github("repo_moved")
    gh.respond(r"^/repos/old-owner/old-repo$", 404, {"message": "Not Found"})
    monkeypatch.setattr(
        detect_move, "execute_session_query", Mock(return_value=Mock()))

    with pytest.raises(RepoGoneException):
        ping_github_for_repo_move(Mock(), None, _repo(), logger)

    assert captured_update["repo_name"] is None
    assert "appears to be deleted" in captured_update["description"]
