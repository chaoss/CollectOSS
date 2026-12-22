"""Checks that the machine learning tasks have what they need to run.

The data analysis tasks use NLTK, and NLTK reads its models and word lists
from data that has to be downloaded separately. If that data is missing the
tasks fail partway through, so collection checks it before it schedules them
and skips them with a warning instead (see #644).
"""
import logging

# NLTK data the data analysis tasks load, as (path used by nltk.data.find,
# package name for nltk.downloader).
REQUIRED_NLTK_DATA = (
    ("corpora/stopwords", "stopwords"),
    ("tokenizers/punkt", "punkt"),
    ("taggers/averaged_perceptron_tagger", "averaged_perceptron_tagger"),
    ("taggers/universal_tagset", "universal_tagset"),
)


class TaskPreconditionNotMet(Exception):
    """A collection task can't run because something it needs is missing."""


def missing_ml_dependencies():
    """Return the names of the missing ML dependencies, or an empty list."""
    try:
        import nltk  # pylint: disable=import-outside-toplevel
    except ImportError:
        return ["nltk"]

    missing = []
    for path, package in REQUIRED_NLTK_DATA:
        try:
            nltk.data.find(path)
        except LookupError:
            missing.append(package)
    return missing


def check_ml_dependencies():
    """Raise TaskPreconditionNotMet if any ML dependency is missing."""
    missing = missing_ml_dependencies()
    if not missing:
        return
    if "nltk" in missing:
        raise TaskPreconditionNotMet(
            "The machine learning tasks need the nltk package, which isn't installed."
        )
    raise TaskPreconditionNotMet(
        "The machine learning tasks need NLTK data that isn't downloaded: "
        f"{', '.join(missing)}. Download it with: "
        f"python -m nltk.downloader {' '.join(missing)}"
    )


def ml_dependencies_ready(logger=None):
    """Return True if the ML tasks can run; log a warning and return False if not."""
    logger = logger or logging.getLogger(__name__)
    try:
        check_ml_dependencies()
    except TaskPreconditionNotMet as e:
        logger.warning(f"Skipping the machine learning phase. {e}")
        return False
    return True
