import logging

import nltk
import pytest

from collectoss.tasks.data_analysis import dependency_check
from collectoss.tasks.data_analysis.dependency_check import (
    TaskPreconditionNotMet,
    check_ml_dependencies,
    missing_ml_dependencies,
    ml_dependencies_ready,
)


def fake_find(available):
    """Return a stand-in for nltk.data.find that only finds the given paths."""
    def find(path):
        if path in available:
            return path
        raise LookupError(f"Resource {path} not found.")
    return find


ALL_PATHS = {path for path, _ in dependency_check.REQUIRED_NLTK_DATA}


def test_nothing_missing_when_all_data_is_present(monkeypatch):
    monkeypatch.setattr(nltk.data, "find", fake_find(ALL_PATHS))
    assert missing_ml_dependencies() == []
    check_ml_dependencies()
    assert ml_dependencies_ready() is True


def test_missing_data_is_listed_by_package_name(monkeypatch):
    monkeypatch.setattr(nltk.data, "find", fake_find(ALL_PATHS - {"corpora/stopwords"}))
    assert missing_ml_dependencies() == ["stopwords"]


def test_check_raises_with_the_download_command(monkeypatch):
    monkeypatch.setattr(nltk.data, "find", fake_find(set()))
    with pytest.raises(TaskPreconditionNotMet) as excinfo:
        check_ml_dependencies()
    message = str(excinfo.value)
    assert "python -m nltk.downloader stopwords punkt" in message


def test_ready_logs_a_warning_instead_of_raising(monkeypatch, caplog):
    monkeypatch.setattr(nltk.data, "find", fake_find(set()))
    with caplog.at_level(logging.WARNING):
        assert ml_dependencies_ready(logging.getLogger("test")) is False
    assert "Skipping the machine learning phase" in caplog.text
