#SPDX-License-Identifier: MIT

import logging
from unittest.mock import MagicMock

import pytest
import sqlalchemy as s
from sqlalchemy.dialects import postgresql

from collectoss.application.db import lib

table = s.Table(
    "items",
    s.MetaData(),
    s.Column("repo_id", s.BigInteger),
    s.Column("src_id", s.BigInteger),
    s.Column("title", s.String),
)


@pytest.mark.unit
def test_rows_are_inserted_in_the_same_order_for_any_input_order(monkeypatch):
    engine = MagicMock()
    execute = engine.begin.return_value.__enter__.return_value.execute
    monkeypatch.setattr(lib, "get_engine", lambda: engine)

    rows = [
        {"repo_id": 2, "src_id": 10, "title": "d"},
        {"repo_id": 1, "src_id": None, "title": "c"},
        {"repo_id": 1, "src_id": 12, "title": "b"},
        {"repo_id": 1, "src_id": 11, "title": "a"},
    ]

    orders = []
    for data in (rows, rows[::-1]):
        lib.bulk_insert_dicts(logging.getLogger(), data, table, ["repo_id", "src_id"])
        params = execute.call_args.args[0].compile(dialect=postgresql.dialect()).params
        orders.append([params[f"title_m{i}"] for i in range(len(rows))])

    assert orders == [["a", "b", "c", "d"]] * 2
