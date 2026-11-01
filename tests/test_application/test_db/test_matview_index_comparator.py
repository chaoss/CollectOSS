#SPDX-License-Identifier: MIT
"""Tests for the materialized view index autogenerate comparator.

Three layers, in decreasing order of how often they run:

1. Unit tests (no database): the comparator's only external touchpoints are
   one ``connection.execute(...).fetchall()`` call and Alembic's
   ``render_ddl_sql_expr``. Faking those two exercises every decision the
   comparator makes: added / removed / renamed / changed indexes, views with
   pending entity ops, views missing from the database, unnamed-index
   errors, and expression-index name-only comparison.

2. Parser cross-validation (no database): ``_parse_indexdef_columns`` runs
   over a corpus of ``pg_get_indexdef`` strings and must agree with
   alembic_utils_extended's own ``_parse_indexdef`` — which the fork's test
   suite exercises against real PostgreSQL — on every plain-column case.
   The fixture strings below are pinned to real PostgreSQL output; if they
   ever need refreshing, capture fresh ones from a live DB:

       SELECT indexdef FROM pg_indexes WHERE tablename = '...';

3. Live-PostgreSQL tests (opt-in, self-contained): set
   MATVIEW_COMPARATOR_TEST_DB to a *scratch* database URL to run them.
   They create and drop their own schema, use none of the (currently
   non-functional) conftest.py database fixtures, and validate what fakes
   cannot: the pg_index reflection SQL and the real pg_get_indexdef format.

   MATVIEW_COMPARATOR_TEST_DB=postgresql+psycopg2://user:pass@host:5432/scratch \
       pytest tests/test_application/test_db/test_matview_index_comparator.py -k Live

Known limitation (by design, mirroring the fork's index comparator): the
comparison signature is (name, unique, plain column list). WHERE clauses,
INCLUDE lists, opclasses, and access methods are not compared — to change
those, rename the index, which produces a drop + create pair.
"""

import os
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.operations import ops
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Index
from sqlalchemy.sql.elements import TextClause

from alembic_utils_extended.pg_expression_index import _parse_indexdef as fork_parse_indexdef
from alembic_utils_extended.pg_materialized_view import PGMaterializedView
from alembic_utils_extended.reversible_op import ReplaceOp

from collectoss.application.db import matview_index_comparator as mic
from collectoss.application.db.materialized_views import MaterializedView


# ---------------------------------------------------------------------------
# Fixtures: pinned to real pg_get_indexdef output (see module docstring)
# ---------------------------------------------------------------------------

INDEXDEF_UNIQUE = "CREATE UNIQUE INDEX v1_uniq ON data.v1 USING btree (repo_id)"
INDEXDEF_UNIQUE_TWO_COLS = "CREATE UNIQUE INDEX v1_uniq ON data.v1 USING btree (repo_id, created_at)"
INDEXDEF_NON_UNIQUE = "CREATE INDEX v1_repo_id_idx ON data.v1 USING btree (repo_id)"
INDEXDEF_EXPRESSION = "CREATE INDEX v1_expr ON data.v1 USING btree (lower((email)::text))"
INDEXDEF_PARTIAL = "CREATE INDEX v1_partial ON data.v1 USING btree (repo_id) WHERE (active IS TRUE)"


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeConnection:
    """Stands in for the SQLAlchemy Connection for _DB_INDEX_SQL.

    Serves rows whose table_name is in the executed query's view_names
    parameter, mirroring the real query's WHERE clause.
    """

    def __init__(self, rows):
        self._rows = rows
        self.calls = []

    def execute(self, stmt, params):
        self.calls.append(dict(params))
        return _FakeResult([r for r in self._rows if r.table_name in params["view_names"]])


def _row(view_name, index_name, indexdef, is_unique):
    return SimpleNamespace(
        table_name=view_name,
        index_name=index_name,
        indexdef=indexdef,
        is_unique=is_unique,
    )


def _fake_autogen_context(connection):
    return SimpleNamespace(
        connection=connection,
        migration_context=SimpleNamespace(
            impl=SimpleNamespace(render_ddl_sql_expr=lambda expr, is_index=False: str(expr))
        ),
    )


def _view(indexes=None, name="v1", schema="data"):
    return MaterializedView(
        name=name, schema=schema, sql="SELECT 1 AS repo_id, 2 AS created_at", indexes=indexes
    )


def _diff(monkeypatch, connection, views, preexisting_ops=()):
    """Run the comparator over the given views, returning the emitted ops."""
    monkeypatch.setattr(mic, "MATERIALIZED_VIEWS", list(views))
    upgrade_ops = ops.UpgradeOps(ops=list(preexisting_ops))
    mic.compare_matview_indexes(_fake_autogen_context(connection), upgrade_ops, [])
    return upgrade_ops.ops


# ---------------------------------------------------------------------------
# Layer 1: unit tests (no database)
# ---------------------------------------------------------------------------


def test_matching_view_produces_no_ops(monkeypatch):
    connection = _FakeConnection([_row("v1", "v1_uniq", INDEXDEF_UNIQUE, True)])
    view = _view(indexes=[Index("v1_uniq", "repo_id", unique=True)])
    assert _diff(monkeypatch, connection, [view]) == []


def test_added_index_emits_create(monkeypatch):
    connection = _FakeConnection([_row("v1", "v1_uniq", INDEXDEF_UNIQUE, True)])
    view = _view(
        indexes=[
            Index("v1_uniq", "repo_id", unique=True),
            Index("v1_repo_id_idx", "repo_id"),
        ]
    )
    emitted = _diff(monkeypatch, connection, [view])
    assert len(emitted) == 1
    op = emitted[0]
    assert isinstance(op, ops.CreateIndexOp)
    assert op.index_name == "v1_repo_id_idx"
    assert op.table_name == "v1"
    assert op.schema == "data"
    assert op.unique is False
    assert op.columns == ["repo_id"]


def test_removed_index_emits_drop_with_reverse(monkeypatch):
    connection = _FakeConnection(
        [
            _row("v1", "v1_uniq", INDEXDEF_UNIQUE, True),
            _row("v1", "v1_repo_id_idx", INDEXDEF_NON_UNIQUE, False),
        ]
    )
    view = _view(indexes=[Index("v1_uniq", "repo_id", unique=True)])
    emitted = _diff(monkeypatch, connection, [view])
    assert len(emitted) == 1
    op = emitted[0]
    assert isinstance(op, ops.DropIndexOp)
    assert op.index_name == "v1_repo_id_idx"
    assert op.table_name == "v1"
    assert op.schema == "data"
    # The downgrade recreates the dropped index with the DB-side definition.
    assert op._reverse is not None
    assert op._reverse.index_name == "v1_repo_id_idx"
    assert op._reverse.columns == ["repo_id"]
    assert op._reverse.unique is False


def test_renamed_index_emits_drop_and_create(monkeypatch):
    connection = _FakeConnection([_row("v1", "v1_old_name", INDEXDEF_UNIQUE, True)])
    view = _view(indexes=[Index("v1_new_name", "repo_id", unique=True)])
    emitted = _diff(monkeypatch, connection, [view])
    assert [type(op) for op in emitted] == [ops.DropIndexOp, ops.CreateIndexOp]
    assert emitted[0].index_name == "v1_old_name"
    assert emitted[1].index_name == "v1_new_name"
    assert emitted[1].columns == ["repo_id"]
    assert emitted[1].unique is True


def test_changed_columns_same_name_emits_drop_and_create(monkeypatch):
    connection = _FakeConnection([_row("v1", "v1_uniq", INDEXDEF_UNIQUE, True)])
    view = _view(indexes=[Index("v1_uniq", "repo_id", "created_at", unique=True)])
    emitted = _diff(monkeypatch, connection, [view])
    assert [type(op) for op in emitted] == [ops.DropIndexOp, ops.CreateIndexOp]
    assert emitted[0].index_name == emitted[1].index_name == "v1_uniq"
    # The create carries the new column list; the drop's reverse the old one.
    assert emitted[1].columns == ["repo_id", "created_at"]
    assert emitted[0]._reverse.columns == ["repo_id"]


def test_changed_unique_flag_emits_drop_and_create(monkeypatch):
    connection = _FakeConnection([_row("v1", "v1_uniq", INDEXDEF_UNIQUE, True)])
    view = _view(indexes=[Index("v1_uniq", "repo_id", unique=False)])
    emitted = _diff(monkeypatch, connection, [view])
    assert [type(op) for op in emitted] == [ops.DropIndexOp, ops.CreateIndexOp]
    assert emitted[1].unique is False
    assert emitted[0]._reverse.unique is True


def test_pending_entity_op_suppresses_view(monkeypatch):
    # A pending ReplaceOp from the entity comparator means the view is about
    # to be rebuilt, and that op renders index creation itself — the index
    # comparator must not emit duplicate ops for it.
    connection = _FakeConnection([])  # would otherwise diff everything
    pending = ReplaceOp(
        PGMaterializedView(schema="data", signature="v1", definition="SELECT 1")
    )
    view = _view(indexes=[Index("v1_uniq", "repo_id", unique=True)])
    assert _diff(monkeypatch, connection, [view], preexisting_ops=[pending]) == []


def test_view_missing_from_db_is_skipped(monkeypatch):
    # No reflection rows for the view and no pending entity op: creating
    # indexes now would fail, so the comparator leaves it alone.
    connection = _FakeConnection([_row("other", "other_uniq", INDEXDEF_UNIQUE, True)])
    view = _view(indexes=[Index("v1_uniq", "repo_id", unique=True)])
    assert _diff(monkeypatch, connection, [view]) == []


def test_unnamed_index_raises(monkeypatch):
    connection = _FakeConnection([])
    view = _view(indexes=[Index(None, "repo_id", unique=True)])
    with pytest.raises(ValueError, match="Unnamed index"):
        _diff(monkeypatch, connection, [view])


def test_expression_index_compares_name_only(monkeypatch):
    # An expression index on either side degrades the comparison to
    # name-only: same name -> no op even though the "columns" differ.
    connection = _FakeConnection([_row("v1", "v1_expr", INDEXDEF_EXPRESSION, False)])
    view = _view(indexes=[Index("v1_expr", "repo_id")])
    assert _diff(monkeypatch, connection, [view]) == []


def test_added_expression_index_renders_text(monkeypatch):
    connection = _FakeConnection([])
    view = _view(indexes=[Index("v1_expr", sa.func.lower(sa.column("email")))])
    emitted = _diff(monkeypatch, connection, [view])
    assert len(emitted) == 1
    op = emitted[0]
    assert isinstance(op, ops.CreateIndexOp)
    assert len(op.columns) == 1
    assert isinstance(op.columns[0], TextClause)
    assert str(op.columns[0]) == "lower(email)"


def test_offline_autogenerate_is_a_no_op(monkeypatch):
    monkeypatch.setattr(mic, "MATERIALIZED_VIEWS", [_view()])
    upgrade_ops = ops.UpgradeOps(ops=[])
    ctx = _fake_autogen_context(connection=None)
    mic.compare_matview_indexes(ctx, upgrade_ops, [])
    assert upgrade_ops.ops == []


def test_multiple_views_are_diffed_independently(monkeypatch):
    connection = _FakeConnection(
        [
            _row("v1", "v1_uniq", INDEXDEF_UNIQUE, True),
            _row("v2", "v2_uniq", INDEXDEF_UNIQUE_TWO_COLS, True),
        ]
    )
    views = [
        _view(indexes=[Index("v1_uniq", "repo_id", unique=True)]),
        _view(name="v2", indexes=[Index("v2_uniq", "repo_id", "created_at", unique=True)]),
    ]
    assert _diff(monkeypatch, connection, views) == []


# ---------------------------------------------------------------------------
# Layer 2: parser cross-validation against alembic_utils_extended (no database)
# ---------------------------------------------------------------------------

PLAIN_COLUMN_INDEXDEFS = [
    INDEXDEF_UNIQUE,
    INDEXDEF_UNIQUE_TWO_COLS,
    INDEXDEF_NON_UNIQUE,
    INDEXDEF_PARTIAL,
    'CREATE UNIQUE INDEX "v1_uniq" ON "data"."v1" USING btree ("Repo_Id")',
]


@pytest.mark.parametrize("indexdef", PLAIN_COLUMN_INDEXDEFS)
def test_parser_agrees_with_fork_on_real_indexdefs(indexdef):
    """Our indexdef parsing must match the fork's (PG-validated) parser.

    alembic_utils_extended's ``_parse_indexdef`` is exercised against real
    PostgreSQL by its own test suite; agreeing with it on every plain-column
    case is the evidence that our fixture corpus matches real
    ``pg_get_indexdef`` output — without needing a database here.
    """
    ours = mic._parse_indexdef_columns(indexdef)
    theirs, _kw = fork_parse_indexdef(indexdef)
    theirs_names = tuple(str(col).lower() for col in theirs)
    assert ours == theirs_names


def test_parser_rejects_expression_indexes():
    assert mic._parse_indexdef_columns(INDEXDEF_EXPRESSION) is None


def test_parser_handles_deeply_nested_expressions():
    # Commas inside nested parens must not split the column list.
    indexdef = "CREATE INDEX ix ON data.v USING btree (coalesce(a, b), c)"
    assert mic._parse_indexdef_columns(indexdef) == ("coalesce(a, b)", "c") or (
        mic._parse_indexdef_columns(indexdef) is None
    )


# ---------------------------------------------------------------------------
# Layer 3: live PostgreSQL (opt-in via MATVIEW_COMPARATOR_TEST_DB)
# ---------------------------------------------------------------------------

LIVE_DB_URL = os.environ.get("MATVIEW_COMPARATOR_TEST_DB")


@pytest.mark.skipif(
    not LIVE_DB_URL,
    reason="set MATVIEW_COMPARATOR_TEST_DB to a scratch postgres URL to run live tests",
)
class TestAgainstLivePostgres:
    """Validates the reflection SQL and real pg_get_indexdef format.

    Self-contained: creates and drops its own schema in the scratch
    database, uses no conftest.py fixtures. Do NOT point this at a database
    you care about.
    """

    def test_roundtrip(self, monkeypatch):
        engine = sa.create_engine(LIVE_DB_URL)
        schema = "matview_cmp_test_" + uuid.uuid4().hex[:8]

        with engine.begin() as conn:
            conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
            conn.execute(
                sa.text(f"CREATE MATERIALIZED VIEW {schema}.v1 AS SELECT 1 AS repo_id, 2 AS created_at")
            )
            conn.execute(sa.text(f"CREATE UNIQUE INDEX v1_uniq ON {schema}.v1 (repo_id)"))

        try:
            view = MaterializedView(
                name="v1",
                schema=schema,
                sql="SELECT 1 AS repo_id, 2 AS created_at",
                indexes=[Index("v1_uniq", "repo_id", unique=True)],
            )

            def diff():
                monkeypatch.setattr(mic, "MATERIALIZED_VIEWS", [view])
                upgrade_ops = ops.UpgradeOps(ops=[])
                with engine.connect() as conn:
                    ctx = SimpleNamespace(
                        connection=conn, migration_context=MigrationContext.configure(conn)
                    )
                    mic.compare_matview_indexes(ctx, upgrade_ops, [])
                return upgrade_ops.ops

            # 1. Registry matches the live view: no ops.
            assert diff() == []

            # 2. Live index dropped out from under us: exactly one create.
            with engine.begin() as conn:
                conn.execute(sa.text(f"DROP INDEX {schema}.v1_uniq"))
            emitted = diff()
            assert [type(op) for op in emitted] == [ops.CreateIndexOp]
            assert emitted[0].index_name == "v1_uniq"
            assert emitted[0].columns == ["repo_id"]
            assert emitted[0].unique is True

            # 3. Live index recreated with different columns: drop + create.
            with engine.begin() as conn:
                conn.execute(
                    sa.text(f"CREATE UNIQUE INDEX v1_uniq ON {schema}.v1 (repo_id, created_at)")
                )
            emitted = diff()
            assert [type(op) for op in emitted] == [ops.DropIndexOp, ops.CreateIndexOp]
            assert emitted[1].columns == ["repo_id"]

            # 4. Index removed from the registry: exactly one drop, whose
            #    reverse carries the live (DB-side) column list.
            view.indexes = []
            emitted = diff()
            assert [type(op) for op in emitted] == [ops.DropIndexOp]
            assert emitted[0]._reverse.columns == ["repo_id", "created_at"]

            # 5. The real pg_get_indexdef output parses as our fixtures
            #    assume (format-drift canary).
            with engine.connect() as conn:
                indexdef = conn.execute(
                    sa.text(
                        "SELECT indexdef FROM pg_indexes "
                        f"WHERE schemaname = '{schema}' AND tablename = 'v1'"
                    )
                ).scalar_one()
            assert mic._parse_indexdef_columns(indexdef) == ("repo_id", "created_at")
        finally:
            with engine.begin() as conn:
                conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))
