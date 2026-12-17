import logging
from unittest.mock import MagicMock, call

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from collectoss.application.db import lib as bulk_insert_module


pytestmark = pytest.mark.database


class TestBase(DeclarativeBase):
    pass


class BulkInsertWidget(TestBase):
    __tablename__ = "bulk_insert_widgets"

    id: Mapped[int] = mapped_column(primary_key=True)
    natural_key: Mapped[str] = mapped_column(unique=True, nullable=False)
    name: Mapped[str | None]
    description: Mapped[str | None]

@pytest.fixture
def widgets_table(isolated_engine):
    BulkInsertWidget.__table__.create(isolated_engine)

    yield BulkInsertWidget

    BulkInsertWidget.__table__.drop(isolated_engine)

@pytest.fixture
def logger():
    return logging.getLogger("test.bulk_insert_dicts")


def get_rows(engine, model):
    with engine.connect() as connection:
        return connection.execute(
            sa.select(model.__table__).order_by(model.natural_key)
        ).mappings().all()


def test_rejects_unsupported_input(logger, widgets_table, monkeypatch):
    get_engine = MagicMock()
    monkeypatch.setattr(bulk_insert_module, "get_engine", get_engine)

    assert bulk_insert_module.bulk_insert_dicts(
        logger,
        "not a dict or list",
        widgets_table,
        ["natural_key"],
    ) is None

    get_engine.assert_not_called()

def test_returns_none_for_empty_list(logger, widgets_table, monkeypatch):
    get_engine = MagicMock()
    monkeypatch.setattr(bulk_insert_module, "get_engine", get_engine)

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [],
        widgets_table,
        ["natural_key"],
    )

    assert result is None
    get_engine.assert_not_called()

def test_rejects_list_containing_non_dict(logger, widgets_table, monkeypatch):
    get_engine = MagicMock()
    monkeypatch.setattr(bulk_insert_module, "get_engine", get_engine)

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [{"natural_key": "one"}, "not a dict"],
        widgets_table,
        ["natural_key"],
    )

    assert result is None
    get_engine.assert_not_called()

def test_returns_none_for_empty_dict(logger, widgets_table, monkeypatch):
    get_engine = MagicMock()
    monkeypatch.setattr(bulk_insert_module, "get_engine", get_engine)

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {},
        widgets_table,
        ["natural_key"],
    )

    assert result is None
    get_engine.assert_not_called()

def test_accepts_single_dict_and_returns_requested_columns(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {
            "natural_key": "one",
            "name": "First widget",
            "description": "test row",
        },
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
    )

    assert result == [
        {
            "natural_key": "one",
            "name": "First widget",
        }
    ]

    rows = get_rows(isolated_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "First widget"
    assert rows[0]["description"] == "test row"


def test_inserts_multiple_rows_and_returns_requested_columns(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [
            {"natural_key": "one", "name": "One"},
            {"natural_key": "two", "name": "Two"},
        ],
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
    )

    # PostgreSQL does not guarantee the order of RETURNING rows.
    assert sorted(result, key=lambda row: row["natural_key"]) == [
        {"natural_key": "one", "name": "One"},
        {"natural_key": "two", "name": "Two"},
    ]


def test_deduplicates_identical_input_rows(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    row = {"natural_key": "same", "name": "Same"}
    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [row, row.copy()],
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
    )

    assert result == [{"natural_key": "same", "name": "Same"}]
    assert len(get_rows(isolated_engine, widgets_table)) == 1


def test_upsert_updates_conflicting_row(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    first_result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Original"},
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
    )

    second_result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Updated"},
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
    )

    assert first_result == [{"natural_key": "one", "name": "Original"}]
    assert second_result == [{"natural_key": "one", "name": "Updated"}]

    rows = get_rows(isolated_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Updated"


def test_upsert_keeps_existing_value_when_excluded_value_is_null(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    bulk_insert_module.bulk_insert_dicts(
        logger,
        {
            "natural_key": "one",
            "name": "Original",
            "description": "Keep me",
        },
        widgets_table,
        ["natural_key"],
    )

    bulk_insert_module.bulk_insert_dicts(
        logger,
        {
            "natural_key": "one",
            "name": None,
            "description": None,
        },
        widgets_table,
        ["natural_key"],
    )

    rows = get_rows(isolated_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Original"
    assert rows[0]["description"] == "Keep me"


def test_do_nothing_on_conflict_preserves_existing_row(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Original"},
        widgets_table,
        ["natural_key"],
        on_conflict_update=False,
    )

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Replacement"},
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
        on_conflict_update=False,
    )

    rows = get_rows(isolated_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Original"

    # The function queries matching rows after DO NOTHING. Its implementation
    # appends those query results to RETURNING results, so duplicates may be
    # present in this list. Assert the returned data includes the stored row.
    assert {
        "natural_key": "one",
        "name": "Original",
    } in result


def test_no_return_columns_executes_insert_and_returns_none(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Inserted"},
        widgets_table,
        ["natural_key"],
    )

    assert result is None

    rows = get_rows(isolated_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Inserted"


def test_string_fields_are_cleaned_before_insert(
    logger, widgets_table, isolated_engine, monkeypatch
):
    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: isolated_engine,
    )

    # This assumes remove_null_characters_from_list_of_dicts removes
    # PostgreSQL-invalid NUL characters without otherwise changing the text.
    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {
            "natural_key": "one",
            "name": "before\x00after",
        },
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
        string_fields=["name"],
    )

    assert result == [{"natural_key": "one", "name": "beforeafter"}]


def test_does_not_clean_fields_when_string_fields_not_provided(
    logger, widgets_table, monkeypatch
):
    cleaner = MagicMock(side_effect=lambda data, fields: data)
    monkeypatch.setattr(
        bulk_insert_module,
        "remove_null_characters_from_list_of_dicts",
        cleaner,
    )

    # No database execution is needed to verify this argument-handling detail;
    # this test mocks the insert path.
    connection = MagicMock()
    connection.execute.return_value.mappings.return_value = []
    engine = MagicMock()

    from contextlib import contextmanager

    @contextmanager
    def begin():
        yield connection

    engine.begin = begin
    monkeypatch.setattr(bulk_insert_module, "get_engine", lambda: engine)

    bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "ordinary"},
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key"],
    )

    cleaner.assert_not_called()


def test_constructs_postgresql_upsert_using_natural_keys(
    logger, widgets_table, monkeypatch
):
    captured = {}

    class FakeConnection:
        def execute(self, statement):
            captured["statement"] = statement
            return MagicMock()

    class FakeEngine:
        def begin(self):
            from contextlib import contextmanager

            @contextmanager
            def transaction():
                yield FakeConnection()

            return transaction()

    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: FakeEngine(),
    )

    bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Widget"},
        widgets_table,
        ["natural_key"],
    )

    sql = str(
        captured["statement"].compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "ON CONFLICT (natural_key) DO UPDATE" in sql
    assert "coalesce" in sql.lower()


def test_constructs_do_nothing_statement_when_updates_disabled(
    logger, widgets_table, monkeypatch
):
    captured = {}

    class FakeConnection:
        def execute(self, statement):
            captured["statement"] = statement
            return MagicMock()

    class FakeEngine:
        def begin(self):
            from contextlib import contextmanager

            @contextmanager
            def transaction():
                yield FakeConnection()

            return transaction()

    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: FakeEngine(),
    )

    bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Widget"},
        widgets_table,
        ["natural_key"],
        on_conflict_update=False,
    )

    sql = str(
        captured["statement"].compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "ON CONFLICT (natural_key) DO NOTHING" in sql


def test_retries_deadlock_then_succeeds(
    logger, widgets_table, monkeypatch
):
    class FakeDeadlockDetected(Exception):
        pass

    class FakeOperationalError(Exception):
        def __init__(self, orig):
            super().__init__("database operation failed")
            self.orig = orig

    monkeypatch.setattr(
        bulk_insert_module,
        "OperationalError",
        FakeOperationalError,
    )
    monkeypatch.setattr(
        bulk_insert_module,
        "DeadlockDetected",
        FakeDeadlockDetected,
    )
    monkeypatch.setattr(bulk_insert_module.time, "sleep", MagicMock())
    monkeypatch.setattr(
		bulk_insert_module.random,
		"choice",
		lambda values: values[0],
	)

    class FakeConnection:
        def __init__(self):
            self.calls = 0

        def execute(self, statement):
            self.calls += 1
            if self.calls == 1:
                raise FakeOperationalError(FakeDeadlockDetected())
            return MagicMock()

    connection = FakeConnection()

    class FakeEngine:
        def begin(self):
            from contextlib import contextmanager

            @contextmanager
            def transaction():
                yield connection

            return transaction()

    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: FakeEngine(),
    )

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "Widget"},
        widgets_table,
        ["natural_key"],
    )

    assert result is None
    assert connection.calls == 2
    bulk_insert_module.time.sleep.assert_called_once_with(10)


def test_raises_after_ten_deadlock_attempts(logger, widgets_table, monkeypatch):
    class FakeDeadlockDetected(Exception):
        pass

    class FakeOperationalError(Exception):
        def __init__(self, orig):
            super().__init__("database operation failed")
            self.orig = orig

    monkeypatch.setattr(
        bulk_insert_module,
        "OperationalError",
        FakeOperationalError,
    )
    monkeypatch.setattr(
        bulk_insert_module,
        "DeadlockDetected",
        FakeDeadlockDetected,
    )
    monkeypatch.setattr(bulk_insert_module.time, "sleep", MagicMock())
    monkeypatch.setattr(
		bulk_insert_module.random,
		"choice",
		lambda values: values[0],
	)

    class FakeConnection:
        def execute(self, statement):
            raise FakeOperationalError(FakeDeadlockDetected())

    class FakeEngine:
        def begin(self):
            from contextlib import contextmanager

            @contextmanager
            def transaction():
                yield FakeConnection()

            return transaction()

    monkeypatch.setattr(
        bulk_insert_module,
        "get_engine",
        lambda: FakeEngine(),
    )

    with pytest.raises(
        Exception,
        match="Unable to insert and return data in 10 attempts",
    ):
        bulk_insert_module.bulk_insert_dicts(
            logger,
            {"natural_key": "one", "name": "Widget"},
            widgets_table,
            ["natural_key"],
        )

    assert bulk_insert_module.time.sleep.call_count == 10


def test_splits_batch_after_non_deadlock_failure(
    logger, widgets_table, monkeypatch
):
    """A failing multi-row batch is retried recursively as smaller batches."""
    calls = []

    class FakeConnection:
        def execute(self, statement):
            # Values are available from the insert statement parameters, but
            # this test only needs to verify that execution is retried.
            calls.append(statement)
            if len(calls) == 1:
                raise RuntimeError("simulated batch failure")
            return MagicMock()

    class FakeEngine:
        def begin(self):
            from contextlib import contextmanager

            @contextmanager
            def transaction():
                yield FakeConnection()

            return transaction()

    monkeypatch.setattr(bulk_insert_module, "get_engine", lambda: FakeEngine())
    monkeypatch.setattr(bulk_insert_module.time, "sleep", MagicMock())

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [
            {"natural_key": "one", "name": "One"},
            {"natural_key": "two", "name": "Two"},
        ],
        widgets_table,
        ["natural_key"],
    )

    assert result is None
    assert len(calls) == 3
    bulk_insert_module.time.sleep.assert_called_once_with(3)


def test_single_row_non_deadlock_failure_is_reraised(
    logger, widgets_table, monkeypatch
):
    error = RuntimeError("simulated failure")

    class FakeConnection:
        def execute(self, statement):
            raise error

    class FakeEngine:
        def begin(self):
            from contextlib import contextmanager

            @contextmanager
            def transaction():
                yield FakeConnection()

            return transaction()

    monkeypatch.setattr(bulk_insert_module, "get_engine", lambda: FakeEngine())

    with pytest.raises(RuntimeError, match="simulated failure"):
        bulk_insert_module.bulk_insert_dicts(
            logger,
            {"natural_key": "one", "name": "One"},
            widgets_table,
            ["natural_key"],
        )