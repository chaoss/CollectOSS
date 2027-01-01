# SPDX-License-Identifier: MIT
"""Database fixture for the GitHub task tests.

The collector helpers under test insert through the application's global
engine (collectoss.application.db.get_engine), which reads the COLLECTOSS_DB
environment variable. This fixture extends collectoss_db_session (root
conftest) by pointing that variable at the isolated schema set and disposing
any cached global engine, so inserts land in the same throwaway schemas the
session sees.
"""
import pytest


@pytest.fixture
def test_db_session(collectoss_db_session, monkeypatch):
    """collectoss_db_session plus the app's global engine pointed at the
    same database."""
    import collectoss.application.db as app_db

    # DatabaseSession.__init__ accepts an engine= argument and stores it
    # as self.engine. That's what makes composition viable here: the depending
    # fixture can recover the isolated engine's URL from
    # collectoss_db_session.engine without re-requesting a new isolated engine.
    monkeypatch.setenv(
        "COLLECTOSS_DB",
        collectoss_db_session.engine.url.render_as_string(hide_password=False),
    )
    # Drop any engine cached from a previous test so get_engine() re-reads
    # COLLECTOSS_DB; drop it again on teardown for the same reason.
    app_db.dispose_database_engine()

    yield collectoss_db_session
    app_db.dispose_database_engine()
