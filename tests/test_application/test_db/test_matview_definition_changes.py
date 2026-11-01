#SPDX-License-Identifier: MIT
"""Tests for materialized view *definition* change detection.

Two parts, split by what can honestly be tested without a database:

1. Registry wiring (no database): the entities handed to
   ``register_entities`` in the alembic env.py must be exact-class
   ``PGMaterializedView`` instances carrying the registry's definition,
   with_data, and indexes. This is the plumbing requirement 1 depends on —
   alembic_utils_extended performs exact-class checks that mis-handle the
   ``MaterializedView`` subclass (spurious DropOps), which is why
   ``to_pg_view()`` exists.

2. Live round-trip (opt-in via MATVIEW_COMPARATOR_TEST_DB): the entity
   comparator's definition-change detection CANNOT be meaningfully faked —
   its mechanism is a savepoint round-trip that asks PostgreSQL itself to
   normalize the SQL, then diffs that against the live view. These tests
   exercise the real thing: match, cosmetic-only change (normalization
   promise), real definition change (ReplaceOp), missing view (CreateOp),
   and index recreation rendered alongside a replace (requirement 3).

   MATVIEW_COMPARATOR_TEST_DB=postgresql+psycopg2://user:pass@host:5432/scratch \
       pytest tests/test_application/test_db/test_matview_definition_changes.py -k Live
"""

import os
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.autogenerate.api import AutogenContext
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Index
from sqlalchemy.orm import Session

from alembic_utils_extended.pg_materialized_view import PGMaterializedView
from alembic_utils_extended.reversible_op import ReplaceOp, render_replace_entity

from collectoss.application.db import matview_index_comparator as mic
from collectoss.application.db.materialized_views import MATERIALIZED_VIEWS, MaterializedView


# ---------------------------------------------------------------------------
# Part 1: registry wiring (no database)
# ---------------------------------------------------------------------------


def test_to_pg_view_produces_exact_class():
    """alembic_utils_extended exact-class checks reject the subclass.

    The entity comparator's allowed-entity-types check uses ``__class__``
    membership; a MaterializedView registered directly causes spurious
    DropOps for every view. to_pg_view() must return a genuine
    PGMaterializedView.
    """
    for view in MATERIALIZED_VIEWS:
        pg_view = view.to_pg_view()
        assert type(pg_view) is PGMaterializedView, (
            f"{view.fqn}: to_pg_view() must return an exact PGMaterializedView, "
            f"got {type(pg_view).__name__}"
        )


def test_to_pg_view_preserves_definition():
    for view in MATERIALIZED_VIEWS:
        pg_view = view.to_pg_view()
        assert pg_view.schema == view.schema
        assert pg_view.signature == view.signature
        assert pg_view.definition == view.definition
        assert pg_view.with_data == view.with_data


def test_to_pg_view_forwards_indexes():
    """Registered entities must carry the registry's indexes.

    Without this, autogenerate renders create/replace ops with no index
    recreation (the pre-fork behavior that destroyed indexes on replace).
    """
    for view in MATERIALIZED_VIEWS:
        pg_view = view.to_pg_view()
        local = sorted((i.name, bool(i.unique)) for i in (view.indexes or []))
        forwarded = sorted((i.name, bool(i.unique)) for i in (pg_view.indexes or []))
        assert local == forwarded, f"{view.fqn}: indexes lost in to_pg_view()"


def test_registry_signatures_are_unique():
    signatures = [(v.schema, v.signature) for v in MATERIALIZED_VIEWS]
    duplicates = {sig for sig in signatures if signatures.count(sig) > 1}
    assert not duplicates, f"Duplicate materialized view registrations: {duplicates}"


def test_registry_indexes_are_named():
    for view in MATERIALIZED_VIEWS:
        for index in view.indexes or []:
            assert index.name, f"Unnamed index on {view.fqn}"


def test_issue_reporter_view_is_not_concurrently_refreshable():
    # Documented exception: this legacy view has only a non-unique index,
    # so the refresh task must fall back to non-concurrent refresh.
    view = next(v for v in MATERIALIZED_VIEWS if v.signature == "issue_reporter_created_at")
    assert not view.has_unique_index


# ---------------------------------------------------------------------------
# Part 2: live round-trip (opt-in via MATVIEW_COMPARATOR_TEST_DB)
# ---------------------------------------------------------------------------

LIVE_DB_URL = os.environ.get("MATVIEW_COMPARATOR_TEST_DB")


@pytest.mark.skipif(
    not LIVE_DB_URL,
    reason="set MATVIEW_COMPARATOR_TEST_DB to a scratch postgres URL to run live tests",
)
class TestDefinitionDetectionAgainstLivePostgres:
    """Exercises alembic_utils_extended's real savepoint round-trip.

    Self-contained: creates and drops its own schema in the scratch
    database, uses no conftest.py fixtures. Do NOT point this at a database
    you care about.
    """

    LIVE_DEFINITION = "SELECT 1 AS repo_id, 2 AS created_at"
    CHANGED_DEFINITION = "SELECT 1 AS repo_id, 2 AS created_at WHERE repo_id > 0"
    COSMETIC_DEFINITION = "select    1 as repo_id, 2 as CREATED_AT"

    @pytest.fixture
    def live_view(self):
        """A matview in the scratch DB plus a matching registry entity.

        Yields (engine, schema, entity) with the view created from
        LIVE_DEFINITION; the entity is mutated by tests as needed.
        """
        engine = sa.create_engine(LIVE_DB_URL)
        schema = "matview_def_test_" + uuid.uuid4().hex[:8]

        with engine.begin() as conn:
            conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
            conn.execute(
                sa.text(f"CREATE MATERIALIZED VIEW {schema}.v1 AS {self.LIVE_DEFINITION}")
            )

        entity = PGMaterializedView(
            schema=schema,
            signature="v1",
            definition=self.LIVE_DEFINITION,
            with_data=False,
            indexes=[Index("v1_uniq", "repo_id", unique=True)],
        )
        try:
            yield engine, schema, entity
        finally:
            with engine.begin() as conn:
                conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))

    def _required_op(self, engine, entity):
        """Run the entity comparator's decision against the live DB."""
        with engine.connect() as conn:
            sess = Session(bind=conn)
            try:
                return entity.get_required_migration_op(sess, dependencies=[])
            finally:
                sess.rollback()
                sess.close()

    def test_matching_definition_returns_none(self, live_view):
        engine, _schema, entity = live_view
        assert self._required_op(engine, entity) is None

    def test_cosmetic_only_change_returns_none(self, live_view):
        # The registry docstring promises "manual SQL normalization is not
        # required": the round-trip through PostgreSQL canonicalizes the
        # SQL, so whitespace/keyword-case differences are not changes.
        engine, _schema, entity = live_view
        entity.definition = self.COSMETIC_DEFINITION
        assert self._required_op(engine, entity) is None

    def test_definition_change_returns_replace_op(self, live_view):
        engine, _schema, entity = live_view
        entity.definition = self.CHANGED_DEFINITION
        op = self._required_op(engine, entity)
        assert isinstance(op, ReplaceOp)
        # The RevertOp's source of truth is the live DB copy, not the local
        # entity — the downgrade must restore the OLD definition.
        assert op.target._version_to_replace is not None
        assert op.target._version_to_replace.definition != entity.definition

    def test_missing_view_returns_create_op(self, live_view):
        engine, schema, _entity = live_view
        missing = PGMaterializedView(
            schema=schema,
            signature="v_does_not_exist",
            definition=self.LIVE_DEFINITION,
            with_data=False,
        )
        from alembic_utils_extended.reversible_op import CreateOp

        assert isinstance(self._required_op(engine, missing), CreateOp)

    def test_replace_renders_index_recreation(self, live_view):
        """Requirement 3: a replace caused by a definition change must
        render op.create_index alongside op.replace_entity."""
        engine, _schema, entity = live_view
        entity.definition = self.CHANGED_DEFINITION
        op = self._required_op(engine, entity)
        assert isinstance(op, ReplaceOp)

        with engine.connect() as conn:
            autogen_context = AutogenContext(MigrationContext.configure(conn))
            rendered = render_replace_entity(autogen_context, op)

        assert "op.replace_entity" in rendered
        assert "op.create_index" in rendered
        assert "v1_uniq" in rendered
        assert "repo_id" in rendered

    def test_index_comparator_defers_to_pending_replace(self, live_view, monkeypatch):
        """Composition contract, live: when the entity comparator emits a
        ReplaceOp for a view, the index comparator must stay silent for it
        (the replace already renders index recreation)."""
        engine, schema, entity = live_view
        entity.definition = self.CHANGED_DEFINITION
        pending = self._required_op(engine, entity)
        assert isinstance(pending, ReplaceOp)

        # Give the index comparator a reason to speak (live index differs
        # from the registry's), then prove the pending op suppresses it.
        with engine.begin() as conn:
            conn.execute(sa.text(f"DROP INDEX {schema}.v1_uniq"))
            conn.execute(
                sa.text(f"CREATE UNIQUE INDEX v1_other_name ON {schema}.v1 (repo_id)")
            )

        monkeypatch.setattr(
            mic, "MATERIALIZED_VIEWS", [MaterializedView(
                name="v1", schema=schema, sql=entity.definition,
                indexes=[Index("v1_uniq", "repo_id", unique=True)],
            )]
        )
        # The comparator appends to upgrade_ops.ops, so success looks like
        # "nothing beyond the pending ReplaceOp", not an empty list.
        assert _run_index_comparator(engine, [pending]) == [pending]


def _run_index_comparator(engine, preexisting_ops):
    from alembic.operations import ops as alembic_ops

    upgrade_ops = alembic_ops.UpgradeOps(ops=list(preexisting_ops))
    with engine.connect() as conn:
        ctx = SimpleNamespace(connection=conn, migration_context=MigrationContext.configure(conn))
        mic.compare_matview_indexes(ctx, upgrade_ops, [])
    return upgrade_ops.ops
