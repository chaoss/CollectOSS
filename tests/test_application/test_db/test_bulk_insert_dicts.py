import logging
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from collectoss.application.db import lib as bulk_insert_module


pytestmark = pytest.mark.database


class WidgetBase(DeclarativeBase):
    pass


class BulkInsertWidget(WidgetBase):
    __tablename__ = "bulk_insert_widgets"

    id: Mapped[int] = mapped_column(primary_key=True)
    natural_key: Mapped[str] = mapped_column(unique=True, nullable=False)
    name: Mapped[str | None]
    description: Mapped[str | None]


class ProjectWidget(WidgetBase):
    __tablename__ = "project_widgets"
    project: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


@pytest.fixture
def widgets_table(isolated_engine):
    BulkInsertWidget.__table__.create(isolated_engine)

    yield BulkInsertWidget

    BulkInsertWidget.__table__.drop(isolated_engine)

@pytest.fixture
def widget_engine(database_engine, blank_db_schema, monkeypatch):
    # Match the application's pool while keeping every connection in the test schema.
    engine = sa.create_engine(
        database_engine.url,
        poolclass=sa.pool.StaticPool,
        connect_args={"options": f"-csearch_path={blank_db_schema},public"},
    )
    monkeypatch.setattr(bulk_insert_module, "get_engine", lambda: engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def logger():
    return logging.getLogger("test.bulk_insert_dicts")


def get_rows(engine, model):
    with engine.connect() as connection:
        return connection.execute(
            sa.select(model.__table__).order_by(model.natural_key)
        ).mappings().all()


def test_rejects_unsupported_input(logger, widgets_table, monkeypatch):
    # An unsupported input type should be rejected before any database work.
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
    # Collectors with no rows to write should return without requesting an engine.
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

@pytest.mark.xfail(
    strict=True, raises=TypeError,
    reason="Only the first list item is validated before deduplication.",
)
def test_rejects_list_containing_non_dict(logger, widgets_table, monkeypatch):
    # A malformed later item should invalidate the batch before any row is written.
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

@pytest.mark.xfail(
    strict=True, raises=KeyError, reason="An empty dict reaches natural-key lookup.",
)
def test_returns_none_for_empty_dict(logger, widgets_table, monkeypatch):
    # An empty record should be skipped before looking up its missing natural key.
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
    logger, widgets_table, widget_engine
):
    # A single dict should persist all supplied fields but return only the requested ones.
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

    rows = get_rows(widget_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "First widget"
    assert rows[0]["description"] == "test row"


def test_inserts_multiple_rows_and_returns_requested_columns(
    logger, widgets_table, widget_engine
):
    # Each key should be stored and returned once, regardless of PostgreSQL row order.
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

    rows = get_rows(widget_engine, widgets_table)
    assert [(row["natural_key"], row["name"]) for row in rows] == [("one", "One"), ("two", "Two")]
    assert sorted(result, key=lambda row: row["natural_key"]) == [
        {"natural_key": row["natural_key"], "name": row["name"]} for row in rows
    ]


@pytest.mark.parametrize("second_name", ["Same", "Different"])
def test_deduplicates_input_rows_by_natural_key(
    logger, widgets_table, widget_engine, second_name
):
    # Repeated keys should produce one stored row and one matching result, even if names differ.
    row = {"natural_key": "same", "name": "Same"}
    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [row, {"natural_key": "same", "name": second_name}],
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "name"],
    )

    rows = get_rows(widget_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] in {"Same", second_name}
    assert rows[0]["natural_key"] == "same"
    assert result == [{"natural_key": "same", "name": rows[0]["name"]}]


def test_upsert_updates_conflicting_row(
    logger, widgets_table, widget_engine
):
    # An upsert should update the stored name and return the new value for the same key.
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

    rows = get_rows(widget_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Updated"


def test_upsert_keeps_existing_value_when_excluded_value_is_null(
    logger, widgets_table, isolated_engine, monkeypatch
):
    # A partial update should change supplied values without erasing fields sent as null.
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
            "name": "Updated",
            "description": None,
        },
        widgets_table,
        ["natural_key"],
    )

    rows = get_rows(isolated_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Updated"
    assert rows[0]["description"] == "Keep me"


def test_do_nothing_on_conflict_preserves_existing_row(
    logger, widgets_table, widget_engine, db_session, monkeypatch
):
    # Ignoring a conflict should return the original values and leave them intact.
    monkeypatch.setattr(bulk_insert_module, "get_session", lambda: db_session)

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

    rows = get_rows(widget_engine, widgets_table)
    assert len(rows) == 1
    assert rows[0]["name"] == "Original"

    assert result == [{"natural_key": "one", "name": "Original"}]


def test_no_return_columns_executes_insert_and_returns_none(
    logger, widgets_table, isolated_engine, monkeypatch
):
    # Omitting return columns should still commit the insert for other connections to see.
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
    logger, widgets_table, widget_engine
):
    # Selected text should survive a NUL byte with only that character replaced.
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

    assert result == [{"natural_key": "one", "name": "before\uFFFDafter"}]
    assert get_rows(widget_engine, widgets_table)[0]["name"] == "before\uFFFDafter"


def test_preserves_ordinary_text_without_string_fields(logger, widgets_table, widget_engine):
    # Without string_fields, preserve whitespace and non-ASCII characters in stored text.
    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        {"natural_key": "one", "name": "  Café  "},
        widgets_table,
        ["natural_key"],
        return_columns=["name"],
    )

    assert result == [{"name": "  Café  "}]
    assert get_rows(widget_engine, widgets_table)[0]["name"] == "  Café  "


def raise_deadlock(conn, cursor, statement, parameters, context, executemany):
    # Fail after PostgreSQL writes so recovery has a real transaction to roll back.
    raise sa.exc.OperationalError(statement, parameters, bulk_insert_module.DeadlockDetected())


def test_retries_deadlock_then_succeeds(logger, widgets_table, widget_engine, monkeypatch):
    # A transient deadlock must not silently lose a write when no columns are requested.
    sa.event.listen(widget_engine, "after_cursor_execute", raise_deadlock, once=True)
    monkeypatch.setattr(bulk_insert_module.time, "sleep", lambda seconds: None)

    result = bulk_insert_module.bulk_insert_dicts(
        logger, {"natural_key": "one"}, widgets_table, ["natural_key"],
    )

    assert result is None
    assert [row["natural_key"] for row in get_rows(widget_engine, widgets_table)] == ["one"]


def test_raises_after_ten_deadlock_attempts(
    logger, widgets_table, widget_engine, isolated_engine, monkeypatch
):
    # Persistent deadlocks should exhaust the retry budget and leave no partial write.
    attempts = 0

    def persistent_deadlock(*args):
        nonlocal attempts
        attempts += 1
        if attempts > 10:
            pytest.fail("Retry limit exceeded")
        raise_deadlock(*args)

    monkeypatch.setattr(bulk_insert_module.time, "sleep", lambda seconds: None)
    sa.event.listen(widget_engine, "after_cursor_execute", persistent_deadlock)

    with pytest.raises(Exception, match=r"\b10 attempts\b"):
        bulk_insert_module.bulk_insert_dicts(
            logger, {"natural_key": "one"}, widgets_table, ["natural_key"],
        )

    assert attempts == 10
    assert get_rows(isolated_engine, widgets_table) == []


class ReplayedBatch(Exception):
    """The original batch ran after its smaller batches committed."""


@pytest.mark.xfail(
    strict=True, raises=ReplayedBatch,
    reason="After both halves succeed the loop executes the parent batch again.",
)
@pytest.mark.parametrize("return_columns", [None, ["natural_key", "id"]], ids=["write", "return"])
def test_splits_batch_after_non_deadlock_failure(
    logger, widgets_table, widget_engine, isolated_engine, monkeypatch, return_columns
):
    # After a split, replaying committed rows can fire update triggers twice even if IDs match.
    parent_attempts = 0
    rows_before_replay = []

    def fail_first_parent(conn, cursor, statement, parameters, context, executemany):
        # Count affected rows so the test is independent of how SQLAlchemy binds values.
        if not context.isinsert or cursor.rowcount != len(batch):
            return
        nonlocal parent_attempts
        parent_attempts += 1
        if parent_attempts == 1:
            raise RuntimeError("simulated batch failure")
        rows_before_replay.extend(get_rows(isolated_engine, widgets_table))

    batch = [{"natural_key": "two"}, {"natural_key": "one"}]
    rollback = MagicMock()
    sa.event.listen(widget_engine, "rollback", rollback)
    sa.event.listen(widget_engine, "after_cursor_execute", fail_first_parent)
    monkeypatch.setattr(bulk_insert_module.time, "sleep", lambda seconds: None)

    result = bulk_insert_module.bulk_insert_dicts(
        logger, batch, widgets_table, ["natural_key"], return_columns=return_columns,
    )

    rollback.assert_called()
    rows = get_rows(isolated_engine, widgets_table)
    assert [row["natural_key"] for row in rows] == ["one", "two"]
    if return_columns:
        assert sorted(result, key=lambda row: row["natural_key"]) == [
            {"natural_key": row["natural_key"], "id": row["id"]} for row in rows
        ]
    else:
        assert result is None

    if parent_attempts == 2:
        assert rows_before_replay == rows
        raise ReplayedBatch("Both smaller batches had committed before the parent replayed")
    assert parent_attempts == 1


def test_single_row_non_deadlock_failure_is_reraised(
    logger, widgets_table, widget_engine
):
    # A single row cannot be split further, so the caller should see the original error.
    def fail_insert(conn, cursor, statement, parameters, context, executemany):
        raise RuntimeError("simulated failure")

    sa.event.listen(widget_engine, "after_cursor_execute", fail_insert, once=True)

    with pytest.raises(RuntimeError, match="simulated failure"):
        bulk_insert_module.bulk_insert_dicts(
            logger,
            {"natural_key": "one", "name": "One"},
            widgets_table,
            ["natural_key"],
        )


@pytest.mark.xfail(
    strict=True, raises=sa.exc.InterfaceError,
    reason="The NullPool fixture closes the cursor before RETURNING rows are fetched.",
)
def test_returning_with_unpooled_connection(logger, widgets_table, isolated_engine, monkeypatch):
    # Callers should receive the requested fields even when the fixture releases the connection.
    monkeypatch.setattr(bulk_insert_module, "get_engine", lambda: isolated_engine)
    try:
        result = bulk_insert_module.bulk_insert_dicts(
            logger, {"natural_key": "one"}, widgets_table, ["natural_key"],
            return_columns=["natural_key"],
        )
    except sa.exc.InterfaceError as error:
        # Only the fetch fails in this regression. The insert has already committed.
        assert "cursor already closed" in str(error.orig)
        assert [row["natural_key"] for row in get_rows(isolated_engine, widgets_table)] == ["one"]
        raise
    assert result == [{"natural_key": "one"}]


class UnexpectedConflictReturn(Exception):
    """A reproduced mismatch in the conflict lookup's returned rows."""


@pytest.mark.xfail(
    strict=True, raises=UnexpectedConflictReturn,
    reason="DO NOTHING appends newly inserted rows from both RETURNING and the lookup.",
)
def test_ignore_returns_new_and_existing_rows_once(
    logger, widgets_table, widget_engine, db_session, monkeypatch
):
    # A mixed batch should report each stored key once so callers do not process it twice.
    monkeypatch.setattr(bulk_insert_module, "get_session", lambda: db_session)
    with widget_engine.begin() as connection:
        connection.execute(sa.insert(widgets_table), {"natural_key": "old", "name": "Original"})

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [{"natural_key": "old", "name": "Ignored"}, {"natural_key": "new", "name": "New"}],
        widgets_table, ["natural_key"], return_columns=["natural_key", "name"],
        on_conflict_update=False,
    )
    stored = [(row["natural_key"], row["name"]) for row in get_rows(widget_engine, widgets_table)]
    assert stored == [("new", "New"), ("old", "Original")]
    returned = sorted((row["natural_key"], row["name"]) for row in result)
    if returned == [("new", "New"), *stored]:
        raise UnexpectedConflictReturn("The new row was returned twice")
    assert returned == stored


@pytest.mark.parametrize("update", [
    True,
    pytest.param(False, marks=pytest.mark.xfail(
        strict=True, raises=UnexpectedConflictReturn,
        reason="DO NOTHING matches key columns independently and returns unrelated pairs.",
    )),
])
def test_conflict_matches_whole_composite_key(
    logger, widget_engine, db_session, monkeypatch, update
):
    # Looking up each column separately can include a pair the caller never requested.
    ProjectWidget.__table__.create(widget_engine)
    monkeypatch.setattr(bulk_insert_module, "get_session", lambda: db_session)
    with widget_engine.begin() as connection:
        connection.execute(sa.insert(ProjectWidget), [
            {"project": 1, "number": 1, "name": "one"},
            {"project": 2, "number": 2, "name": "two"},
            {"project": 1, "number": 2, "name": "unrelated"},
        ])

    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [{"project": 1, "number": 1, "name": "updated one"},
         {"project": 2, "number": 2, "name": "updated two"}],
        ProjectWidget, ["project", "number"], return_columns=["name"],
        on_conflict_update=update,
    )
    expected = ["updated one", "updated two"] if update else ["one", "two"]
    with widget_engine.connect() as connection:
        stored = set(connection.execute(sa.select(
            ProjectWidget.project, ProjectWidget.number, ProjectWidget.name
        )))
    assert stored == {(1, 1, expected[0]), (2, 2, expected[1]), (1, 2, "unrelated")}

    returned = sorted(row["name"] for row in result)
    if not update and returned == ["one", "two", "unrelated"]:
        raise UnexpectedConflictReturn("The lookup returned an unrelated key pair")
    assert returned == expected


@pytest.mark.parametrize("update", [True, False], ids=["update", "ignore"])
def test_deadlock_retry_returns_committed_ids(
    logger, widgets_table, widget_engine, isolated_engine, db_session, monkeypatch, update
):
    # After rollback, each returned ID must still identify the correct row in either mode.
    original = [
        {"natural_key": key, "name": "Original"} for key in ("one", "two", "three")
    ]
    with widget_engine.begin() as connection:
        connection.execute(sa.insert(widgets_table), original)
    before = get_rows(isolated_engine, widgets_table)
    monkeypatch.setattr(bulk_insert_module, "get_session", lambda: db_session)

    rollback = MagicMock()
    sa.event.listen(widget_engine, "rollback", rollback)
    sa.event.listen(widget_engine, "after_cursor_execute", raise_deadlock, once=True)
    monkeypatch.setattr(bulk_insert_module.time, "sleep", lambda seconds: None)
    result = bulk_insert_module.bulk_insert_dicts(
        logger,
        [{"natural_key": key, "name": "Updated"} for key in ("two", "one", "three")],
        widgets_table,
        ["natural_key"],
        return_columns=["natural_key", "id"],
        on_conflict_update=update,
    )

    rollback.assert_called()
    rows = get_rows(isolated_engine, widgets_table)
    name = "Updated" if update else "Original"
    assert rows == [dict(row, name=name) for row in before]
    assert sorted(result, key=lambda row: row["natural_key"]) == [
        {"natural_key": row["natural_key"], "id": row["id"]} for row in rows
    ]
