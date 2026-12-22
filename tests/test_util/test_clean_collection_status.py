import datetime
import importlib
import logging
import sys

import pytest

from collectoss.application import logs
from collectoss.application.db.models import CollectionStatus, Repo, RepoGroup

LAST_COLLECTED = datetime.datetime(2026, 12, 16, 21, 12, 3)


def _add_repo(session, repo_id, facade_status, facade_data_last_collected=None):
    session.add(Repo(repo_id=repo_id, repo_group_id=1, repo_git=f"https://github.com/example/repo{repo_id}"))
    session.flush()
    session.add(CollectionStatus(
        repo_id=repo_id,
        facade_status=facade_status,
        facade_data_last_collected=facade_data_last_collected,
    ))


def _facade_status(session, repo_id):
    session.expire_all()
    status = session.query(CollectionStatus).filter_by(repo_id=repo_id).one()
    return status.facade_status, status.facade_data_last_collected


class _PlainLogger:
    """Stands in for SystemLogger, which reads the logging config from the
    CollectOSS database as soon as service_manager is imported."""

    def __init__(self, logger_name, *args, **kwargs):
        self.logger_name = logger_name

    def get_logger(self):
        return logging.getLogger(self.logger_name)


@pytest.fixture(name="clean_collection_status")
def clean_collection_status_fixture(monkeypatch):
    monkeypatch.setattr(logs, "SystemLogger", _PlainLogger)
    monkeypatch.delitem(sys.modules, "collectoss.application.service_manager", raising=False)
    service_manager = importlib.import_module("collectoss.application.service_manager")
    return service_manager.clean_collection_status


@pytest.fixture(name="session")
def session_with_repo_group(collectoss_db_session):
    collectoss_db_session.add(RepoGroup(repo_group_id=1, rg_name="test group"))
    collectoss_db_session.commit()
    return collectoss_db_session


@pytest.mark.database
def test_failed_clone_with_collection_date_does_not_crash(session, clean_collection_status):
    """A leftover Failed Clone row with a collection date crashed startup (#209)."""
    _add_repo(session, 1, "Failed Clone", LAST_COLLECTED)
    session.commit()

    clean_collection_status(session)

    assert _facade_status(session, 1) == ("Error", LAST_COLLECTED)


@pytest.mark.database
def test_failed_clone_without_collection_date_goes_back_to_pending(session, clean_collection_status):
    _add_repo(session, 2, "Failed Clone")
    session.commit()

    clean_collection_status(session)

    assert _facade_status(session, 2) == ("Pending", None)


@pytest.mark.database
def test_initializing_goes_back_to_pending(session, clean_collection_status):
    _add_repo(session, 3, "Initializing")
    session.commit()

    clean_collection_status(session)

    assert _facade_status(session, 3) == ("Pending", None)
