# SPDX-License-Identifier: MIT
import json
from io import StringIO

import pytest

from collectoss.tasks.git.dependency_libyear_tasks.libyear_util.npm_parser import (
    parse_package_json,
)


@pytest.mark.unit
@pytest.mark.parametrize("sections, expected", [
    ({"dependencies": {"lodash": "^4"}}, [("lodash", "^4", "runtime")]),
    ({"devDependencies": {"mocha": "~10"}}, [("mocha", "~10", "development")]),
    (
        {"dependencies": {"lodash": "^4"}, "devDependencies": {"mocha": "~10"}},
        [("lodash", "^4", "runtime"), ("mocha", "~10", "development")],
    ),
    ({}, []),
])
def test_parse_package_json_optional_sections(sections, expected):
    manifest = {"name": "example", **sections}
    dependencies = parse_package_json(StringIO(json.dumps(manifest)))
    assert dependencies == [
        {"name": name, "requirement": version, "type": kind, "package": "NPM"}
        for name, version, kind in expected
    ]
