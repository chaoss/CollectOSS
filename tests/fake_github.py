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
}


class FakeGitHub:
    """Answers GitHub API requests from a list of rules and records them."""

    def __init__(self, rules):
        self.rules = list(rules)
        self.requests = []   # (method, path) of every request
        self.unmatched = []  # requests no rule could answer

    def respond(self, path_regex, status, body):
        """Add a rule that takes priority over the scenario's rules."""
        self.rules.insert(0, (path_regex, status, body))

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Return the first matching rule's response, or 501 if none match."""
        path = request.url.path
        self.requests.append((request.method, path))
        for regex, status, body in self.rules:
            if re.search(regex, path):
                return httpx.Response(status, json=body)
        self.unmatched.append(f"{request.method} {path}")
        return httpx.Response(501, json={"message": "FakeGitHub has no rule for this path"})
