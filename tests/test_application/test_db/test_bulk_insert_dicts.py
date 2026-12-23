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


def inserted_titles(monkeypatch, data, **kwargs):
    engine = MagicMock()
    execute = engine.begin.return_value.__enter__.return_value.execute
    monkeypatch.setattr(lib, "get_engine", lambda: engine)

    lib.bulk_insert_dicts(logging.getLogger(), data, table, ["repo_id", "src_id"], **kwargs)
    params = execute.call_args.args[0].compile(dialect=postgresql.dialect()).params
    return [params[f"title_m{i}"] for i in range(len(data))]


# 9 < 10 only holds for a numeric sort
rows = [
    {"repo_id": 1, "src_id": 10, "title": "b"},
    {"repo_id": 1, "src_id": None, "title": "c"},
    {"repo_id": 1, "src_id": 9, "title": "a"},
]


@pytest.mark.unit
@pytest.mark.parametrize("data", [rows, rows[::-1]])
def test_sort_key_gives_one_numeric_order_with_none_last(monkeypatch, data):
    assert inserted_titles(monkeypatch, data, sort_key="src_id") == ["a", "b", "c"]


@pytest.mark.unit
def test_order_is_kept_without_sort_key(monkeypatch):
    assert inserted_titles(monkeypatch, rows) == ["b", "c", "a"]
