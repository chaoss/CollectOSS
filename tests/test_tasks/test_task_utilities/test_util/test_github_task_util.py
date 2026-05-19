import pytest
from collectoss.tasks.github.util.util import get_owner_repo


def test_get_owner_repo_https_url():
    owner, repo = get_owner_repo("https://github.com/chaoss/augur")
    assert owner == "chaoss"
    assert repo == "augur"


def test_get_owner_repo_https_url_with_git_suffix():
    owner, repo = get_owner_repo("https://github.com/chaoss/augur.git")
    assert owner == "chaoss"
    assert repo == "augur"


def test_get_owner_repo_https_url_with_trailing_slash():
    owner, repo = get_owner_repo("https://github.com/chaoss/augur/")
    assert owner == "augur"
    assert repo == ""


def test_get_owner_repo_ssh_url():
    owner, repo = get_owner_repo("git@github.com:chaoss/augur".replace(":", "/"))
    assert owner == "chaoss"
    assert repo == "augur"


def test_get_owner_repo_gitlab_url():
    owner, repo = get_owner_repo("https://gitlab.com/some-org/some-repo.git")
    assert owner == "some-org"
    assert repo == "some-repo"


def test_get_owner_repo_deeply_nested_url():
    owner, repo = get_owner_repo("https://github.com/org/subgroup/my-repo")
    assert owner == "subgroup"
    assert repo == "my-repo"