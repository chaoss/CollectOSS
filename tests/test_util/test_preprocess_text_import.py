import importlib

import pytest

MODULE = "collectoss.tasks.data_analysis.message_insights.preprocess_text"

# nltk.corpus on the nltk package is a lazy wrapper, so patch the real module.
NLTK_CORPUS = importlib.import_module("nltk.corpus")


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


@pytest.fixture(name="preprocess_text")
def preprocess_text_fixture():
    module = importlib.import_module(MODULE)
    module.get_stopwords.cache_clear()
    yield module
    module.get_stopwords.cache_clear()


def test_import_does_not_need_stopwords(monkeypatch):
    fake = FakeStopwords()
    monkeypatch.setattr(NLTK_CORPUS, "stopwords", fake)
    module = importlib.import_module(MODULE)
    try:
        importlib.reload(module)
        assert fake.calls == []
    finally:
        monkeypatch.undo()
        importlib.reload(module)


def test_stopwords_are_loaded_once_on_first_use(monkeypatch, preprocess_text):
    fake = FakeStopwords(["the", "a"])
    monkeypatch.setattr(preprocess_text, "stopwords", fake)
    assert preprocess_text.get_stopwords() == frozenset({"the", "a"})
    preprocess_text.get_stopwords()
    assert fake.calls == ["english"]


def test_missing_stopwords_still_fail_when_used(monkeypatch, preprocess_text):
    monkeypatch.setattr(preprocess_text, "stopwords", FakeStopwords())
    with pytest.raises(LookupError):
        preprocess_text.get_stopwords()
