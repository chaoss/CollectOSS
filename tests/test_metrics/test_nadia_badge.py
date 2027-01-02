# SPDX-License-Identifier: MIT
from uuid import UUID

import pytest
from flask import Flask
from sqlalchemy import text


@pytest.mark.database
def test_nadia_badge_without_dashboard_view(isolated_collectoss_engine, monkeypatch):
    # The metric decorator reads its development flag when imported.
    monkeypatch.setenv("COLLECTOSS_DEV", "1")
    from collectoss.api.metrics.repo_meta import nadia_project_labeling_badge

    app = Flask(__name__)
    app.engine = isolated_collectoss_engine
    actors = [{"actor": UUID(int=i)} for i in range(1, 7)]
    add_pr = text("INSERT INTO data.pull_requests (repo_id, pr_augur_contributor_id) "
                  "VALUES (:repo, :actor)")
    with app.engine.begin() as conn:
        conn.execute(text("DROP MATERIALIZED VIEW IF EXISTS data.explorer_contributor_actions"))
        conn.execute(text("INSERT INTO data.repo_groups (repo_group_id, rg_name) VALUES (1, 'test')"))
        conn.execute(text("INSERT INTO data.repo (repo_id, repo_group_id, repo_name, repo_git) "
                          "VALUES (1, 1, 'badge', 'fixture:1'), (2, 1, 'other', 'fixture:2')"))
        conn.execute(text("INSERT INTO data.repo_info (repo_id, stars_count) VALUES (1, 50)"))
        conn.execute(text("INSERT INTO data.contributors (cntrb_id) VALUES (:actor)"), actors)
        conn.execute(text("INSERT INTO data.issues (repo_id, reporter_id) VALUES (1, :actor)"), actors[:5])
        conn.execute(add_pr, [{"repo": 1, **actors[0]}, {"repo": 2, **actors[5]}])

    with app.app_context():
        # A repeated actor and another repository's PR must not become a sixth contributor.
        assert nadia_project_labeling_badge(1, 1).to_dict("records") == [
            {"repo_name": "badge", "nadia_badge_level": "toy"}]
        with app.engine.begin() as conn:
            conn.execute(add_pr, {"repo": 1, **actors[5]})
        assert nadia_project_labeling_badge(1, 1).to_dict("records") == [
            {"repo_name": "badge", "nadia_badge_level": "contribMid"}]
        assert nadia_project_labeling_badge(1, 999).to_dict("records") == [
            {"nadia_badge_level": "unknown"}]
