# SPDX-License-Identifier: MIT
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
from flask import Flask


@pytest.mark.unit
@pytest.mark.parametrize("scope, parameter", [
    ("repos", "repo_id"),
    ("repo-groups", "repo_group_id"),
])
def test_get_issues_by_scope(scope, parameter):
    app = Flask(__name__)
    app.testing = True
    app.engine = MagicMock()
    pandas = Mock()
    pandas.read_sql.return_value.to_json.return_value = "[]"

    # Register the real routes without starting the database-backed API server.
    path = Path(__file__).parents[2] / "collectoss/api/routes/util.py"
    spec = spec_from_file_location("collectoss.api.routes.util", path)
    with patch.dict(sys.modules, {
        "collectoss.api.routes": SimpleNamespace(API_VERSION="api/unstable"),
        "collectoss.api.server": SimpleNamespace(app=app),
        "collectoss.application.logs": Mock(),
        "pandas": pandas,
    }):
        spec.loader.exec_module(module_from_spec(spec))

    response = app.test_client().get(f"/api/unstable/{scope}/42/get-issues")
    assert response.status_code == 200
    assert pandas.read_sql.call_args.kwargs["params"] == {parameter: "42"}
