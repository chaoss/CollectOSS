import importlib

import nltk
import pytest

MODULE = "collectoss.tasks.data_analysis.message_insights.preprocess_text"


class FakeStopwords:
    """Stands in for nltk.corpus.stopwords so the tests don't need NLTK data."""

    def __init__(self, words=None):
        self._words = words
        self.calls = []

    def words(self, language):
        self.calls.append(language)
        if self._words is None:
            raise LookupError("Resource stopwords not found.")
        return self._words


def test_import_does_not_need_stopwords(monkeypatch):
    fake = FakeStopwords()
    monkeypatch.setattr(nltk.corpus, "stopwords", fake)
    module = importlib.import_module(MODULE)
    importlib.reload(module)
    assert fake.calls == []


def test_stopwords_are_loaded_once_on_first_use(monkeypatch):
    fake = FakeStopwords(["the", "a"])
    monkeypatch.setattr(nltk.corpus, "stopwords", fake)
    module = importlib.import_module(MODULE)
    module.get_stopwords.cache_clear()
    try:
        assert module.get_stopwords() == frozenset({"the", "a"})
        module.get_stopwords()
        assert fake.calls == ["english"]
    finally:
        module.get_stopwords.cache_clear()


def test_missing_stopwords_still_fail_when_used(monkeypatch):
    monkeypatch.setattr(nltk.corpus, "stopwords", FakeStopwords())
    module = importlib.import_module(MODULE)
    module.get_stopwords.cache_clear()
    try:
        with pytest.raises(LookupError):
            module.get_stopwords()
    finally:
        module.get_stopwords.cache_clear()
