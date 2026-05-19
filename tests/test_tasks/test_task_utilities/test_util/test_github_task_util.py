import pytest
from collectoss.tasks.github.util.util import get_owner_repo

class TestGetOwnerRepo:
    def test_get_owner_repo_https_url(self):
        owner, repo = get_owner_repo("https://github.com/chaoss/collectoss")
        assert owner == "chaoss"
        assert repo == "collectoss"


    def test_get_owner_repo_https_url_with_git_suffix(self):
        owner, repo = get_owner_repo("https://github.com/chaoss/collectoss.git")
        assert owner == "chaoss"
        assert repo == "collectoss"


    def test_get_owner_repo_https_url_with_trailing_slash(self):
        owner, repo = get_owner_repo("https://github.com/chaoss/collectoss/")
        assert owner == "chaoss"
        assert repo == "collectoss"


    def test_get_owner_repo_gitlab_url(self):
        owner, repo = get_owner_repo("https://gitlab.com/some-org/some-repo.git")
        assert owner == "some-org"
        assert repo == "some-repo"


    def test_get_owner_repo_deeply_nested_url(self):
        owner, repo = get_owner_repo("https://github.com/org/subgroup/my-repo")
        assert owner == "subgroup"
        assert repo == "my-repo"