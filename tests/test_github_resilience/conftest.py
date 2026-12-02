# SPDX-License-Identifier: MIT
"""
Makes the GitHub collector modules importable with no token, network,
database or Redis, by stubbing the Celery app they decorate tasks with.

The fake_github fixture these tests use lives in the repository root
conftest.py; see tests/test_github_resilience/README.md for how to add a
scenario.
"""
import os
import sys
import types

from unittest.mock import Mock

# issues.py reads this flag from the database at import time unless it is set.
os.environ.setdefault("COLLECTOSS_DEV", "1")


def _task(*args, **kwargs):
    """Stand-in for @celery.task: tasks need a database, so calling one raises."""
    def decorate(func):
        def needs_database(*a, **kw):
            raise RuntimeError(
                f"{func.__name__} is a Celery task and needs a database. "
                "Test the helper function it calls instead."
            )
        return needs_database

    if len(args) == 1 and callable(args[0]) and not kwargs:  # bare @celery.task
        return decorate(args[0])
    return decorate


# The real celery_app module reads Redis settings from the database at import time.
_celery_stub = types.ModuleType("collectoss.tasks.init.celery_app")
_celery_stub.celery_app = Mock(task=_task)
for _name in ("CoreRepoCollectionTask", "SecondaryRepoCollectionTask",
              "FacadeRepoCollectionTask", "MLRepoCollectionTask"):
    setattr(_celery_stub, _name, type(_name, (), {}))
# setdefault keeps any module already imported under this name, so if another
# test imports the real celery_app first, the stub is ignored and these tests
# depend on test order. Assigning sys.modules[...] directly would avoid that.
sys.modules.setdefault("collectoss.tasks.init.celery_app", _celery_stub)
