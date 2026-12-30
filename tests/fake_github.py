# SPDX-License-Identifier: MIT
"""Fake GitHub API for tests: answers GitHub API requests from scenario rules.

    def test_something(fake_github):
        gh = fake_github("issues_and_prs_disabled")
        ...call a collector function and assert on the result...

The fake_github fixture that wires this into pytest lives in the repository
root conftest.py; see tests/test_github_resilience/README.md for how to add a
scenario.

This module deliberately imports nothing from collectoss: it is plain data
plus an httpx transport handler, so it stays usable and reviewable on its own.
"""
import re

import httpx

GH_REPO = r"^/repos/[^/]+/[^/]+$"
GH_ISSUES = r"/issues$"
GH_ISSUE_COMMENTS = r"/issues/\d+/comments$"  # one issue or PR
GH_ALL_COMMENTS = r"/issues/comments$"        # whole repo, issues and PRs
GH_PULLS = r"/pulls$"

GH_NOT_FOUND = {"message": "Not Found"}
GH_ISSUES_GONE = {"message": "Issues are disabled for this repo"}
GH_COMMENT = {"id": 1, "body": "hello"}
GH_PULL_MINIMAL = {"number": 1}

# scenario -> [(path regex, status, JSON body)]; the first matching rule wins.
# "Observed" = checked against the real GitHub API on that repository and date.
SCENARIOS = {
    "normal": [
        (GH_REPO, 200, {"has_issues": True, "has_pull_requests": True}),
        (GH_ISSUE_COMMENTS, 200, [GH_COMMENT]),
        (GH_ALL_COMMENTS, 200, [GH_COMMENT]),
        (GH_ISSUES, 200, [{"number": 2}]),
        (GH_PULLS, 200, [GH_PULL_MINIMAL]),
    ],
    # Observed 2026-11-09 on openshift/release.
    "issues_disabled": [
        (GH_REPO, 200, {"has_issues": False, "has_pull_requests": True}),
        (GH_ISSUE_COMMENTS, 410, GH_ISSUES_GONE),
        (GH_ALL_COMMENTS, 200, [GH_COMMENT]),
        (GH_ISSUES, 200, [{"number": 1, "pull_request": {}}]),
        (GH_PULLS, 200, [GH_PULL_MINIMAL]),
    ],
    # Observed 2026-11-09 on kubernetes/apiextensions-apiserver.
    "issues_and_prs_disabled": [
        (GH_REPO, 200, {"has_issues": False, "has_pull_requests": False}),
        (GH_ISSUE_COMMENTS, 410, GH_ISSUES_GONE),
        (GH_ALL_COMMENTS, 404, GH_NOT_FOUND),
        (GH_ISSUES, 200, []),
        (GH_PULLS, 404, GH_NOT_FOUND),
    ],
    # Observed 2026-11-09 on github/roadmap.
    "prs_disabled": [
        (GH_REPO, 200, {"has_issues": True, "has_pull_requests": False}),
        (GH_ISSUE_COMMENTS, 200, [GH_COMMENT]),
        (GH_ALL_COMMENTS, 200, [GH_COMMENT]),
        (GH_ISSUES, 200, [{"number": 2}]),
        (GH_PULLS, 404, GH_NOT_FOUND),
    ],
    # Observed 2026-11-09 on a repository name that does not exist.
    "repo_not_found": [
        (r"^/repos/", 404, GH_NOT_FOUND),
    ],
    # A renamed/transferred repo: GitHub answers the old location with a
    # 301 to the repo's API URL, whose payload reports the canonical-case
    # full_name. Shape checked against the GitHub API redirect behaviour
    # documented for renamed repositories.
    "repo_moved": [
        (r"^/repos/old-owner/old-repo$", 301,
         {"message": "Moved Permanently"},
         {"Location": "https://api.github.com/repositories/1"}),
        (r"^/repositories/1$", 200, {"full_name": "NVIDIA-NeMo/Guardrails"}),
    ],
}


def _gh_user(login, user_id):
    """Minimal GitHub user object, shape-accurate for the keys collectors read
    (extract_needed_contributor_data requires login and id; the rest are
    fetched with .get())."""
    return {
        "login": login,
        "id": user_id,
        "node_id": f"MDQ6VXNlcj{user_id}",
        "url": f"https://api.github.com/users/{login}",
        "html_url": f"https://github.com/{login}",
        "type": "User",
        "site_admin": False,
        "created_at": "2020-01-01T00:00:00Z",
    }


def _gh_label(name, label_id):
    """Minimal GitHub label object (extract_needed_pr_label_data)."""
    return {
        "id": label_id,
        "node_id": f"MDU6TGFiZWw{label_id}",
        "url": f"https://api.github.com/repos/operate-first/blueprint/labels/{name}",
        "name": name,
        "color": "d4c5f9",
        "default": False,
    }


def _gh_pr(number, author, *, labels=(), assignees=(), reviewers=(),
           head_user=None, base_user=None, state="closed", merged=True):
    """Minimal GitHub pull request object covering every key the PR
    collectors read (extract_needed_pr_data and friends)."""
    head_user = author if head_user is None else head_user
    base_user = author if base_user is None else base_user
    url = f"https://api.github.com/repos/operate-first/blueprint/pulls/{number}"
    return {
        "url": url,
        "id": 5000 + number,
        "node_id": f"MDExOlB1bGxSZXF1ZXN0NTAwMHsK{number}",
        "html_url": f"https://github.com/operate-first/blueprint/pull/{number}",
        "diff_url": f"{url}.diff",
        "patch_url": f"{url}.patch",
        "issue_url": f"https://api.github.com/repos/operate-first/blueprint/issues/{number}",
        "commits_url": f"{url}/commits",
        "review_comments_url": f"{url}/comments",
        "review_comment_url": f"https://api.github.com/repos/operate-first/blueprint/pulls/comments{{/number}}",
        "comments_url": f"https://api.github.com/repos/operate-first/blueprint/issues/{number}/comments",
        "statuses_url": f"{url}/statuses",
        "number": number,
        "state": state,
        "locked": False,
        "title": f"pull request {number}",
        "user": author,
        "body": f"body of pull request {number}",
        "created_at": "2021-01-01T12:00:00Z",
        "updated_at": "2021-01-02T12:00:00Z",
        "closed_at": "2021-01-03T12:00:00Z",
        "merged_at": "2021-01-03T12:00:00Z" if merged else None,
        "merge_commit_sha": f"000000000000000000000000000000000000000{number}",
        "head": {
            "label": f"{head_user['login']}:feature-{number}",
            "ref": f"feature-{number}",
            "sha": f"111111111111111111111111111111111111111{number}",
            "user": head_user,
        },
        "base": {
            "label": f"{base_user['login']}:main",
            "ref": "main",
            "sha": "2222222222222222222222222222222222222222",
            "user": base_user,
        },
        "author_association": "CONTRIBUTOR",
        "labels": list(labels),
        "assignees": list(assignees),
        "requested_reviewers": list(reviewers),
    }


# Pull requests served by the "pull_requests" scenario, one per PR number the
# collection tests use. Shapes vary (labels/assignees/reviewers present or
# absent, distinct head/base users) so the counting assertions are meaningful.
GH_PRS = {
    1: _gh_pr(1, _gh_user("goern", 260331),
              labels=[_gh_label("adr", 101), _gh_label("documentation", 102)],
              assignees=[_gh_user("tumido", 3404543)],
              reviewers=[_gh_user("HumairAK", 14881009)]),
    2: _gh_pr(2, _gh_user("tumido", 3404543)),
    3: _gh_pr(3, _gh_user("sallyom", 4437209),
              labels=[_gh_label("bug", 103)]),
    4: _gh_pr(4, _gh_user("msynenko", 29142709),
              assignees=[_gh_user("goern", 260331), _gh_user("tumido", 3404543)]),
    5: _gh_pr(5, _gh_user("Preeticp", 29044543),
              reviewers=[_gh_user("sallyom", 4437209), _gh_user("msynenko", 29142709)]),
    6: _gh_pr(6, _gh_user("errez00", 40670759),
              labels=[_gh_label("size/XS", 104)],
              assignees=[_gh_user("HumairAK", 14881009)],
              reviewers=[_gh_user("Preeticp", 29044543)]),
    7: _gh_pr(7, _gh_user("HumairAK", 14881009),
              head_user=_gh_user("sallyom", 4437209),
              base_user=_gh_user("goern", 260331)),
    26: _gh_pr(26, _gh_user("errez00", 40670759), merged=False),
}

# Pull requests for the PR collection tests: each PR is served both
# individually and in the repo-wide list.
SCENARIOS["pull_requests"] = [
    *((rf"^/repos/operate-first/blueprint/pulls/{number}$", 200, pr)
      for number, pr in sorted(GH_PRS.items())),
    (GH_PULLS, 200, list(GH_PRS.values())),
]


class FakeGitHub:
    """Answers GitHub API requests from a list of rules and records them."""

    def __init__(self, rules):
        self.rules = list(rules)
        self.requests = []   # (method, path) of every request
        self.unmatched = []  # requests no rule could answer

    def respond(self, path_regex, status, body, headers=None):
        """Add a rule that takes priority over the scenario's rules."""
        self.rules.insert(0, (path_regex, status, body, headers))

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Return the first matching rule's response, or 501 if none match."""
        path = request.url.path
        self.requests.append((request.method, path))
        for rule in self.rules:
            regex, status, body = rule[:3]
            headers = rule[3] if len(rule) > 3 else None
            if re.search(regex, path):
                return httpx.Response(status, json=body, headers=headers)
        self.unmatched.append(f"{request.method} {path}")
        return httpx.Response(501, json={"message": "FakeGitHub has no rule for this path"})
