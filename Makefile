#SPDX-License-Identifier: MIT

.PHONY: test test-data test-application test-metric-routes test-python-versions typecheck

default:
	@ echo "Testing Commands:"
	@ echo "    test-data                       Start the testing dataset Docker database"
	@ echo "    test                            Runs all tests"
	@ echo "    test-api                        Run all API tests"
	@ echo
	@ echo "Documentation Commands:"
	@ echo "    docs                            Generates the documentation"
	@ echo "    docs-view                       Generates the documentation, then opens it for local viewing"

lint:
	@ pylint collectoss
lint-count:
	@ pylint collectoss | wc -l
lint-docs:
	@ pylint collectoss | grep docstring
lint-docs-missing:
	@ pylint collectoss | grep docstring | wc -l

lint-github-tasks-count:
	@ pylint collectoss | grep collectoss/tasks/github/ | wc -l

#
# Testing
#



# https://docs.collectoss.org/en/latest/development-guide/testing/toc.html
test:
	uv run pytest
	# @ pytest tests/test_tasks/test_github_tasks/
	# @ python3 tests/start_server.py
	# @ pytest tests/test_metrics/test_metrics_functionality/ tests/test_routes/test_api_functionality/ tests/test_tasks/ tests/test_application/ 
	# @ python3 tests/stop_server.py

# test-api:
	# @ python3 tests/start_server.py
	# @ pytest tests/test_metrics/test_metrics_functionality/ tests/test_routes/test_api_functionality/
	# @ python3 tests/stop_server.py

test-db:
	docker compose -f tests/docker-compose.yml up --wait -d
	echo "COLLECTOSS_TEST_DB=postgresql+psycopg2://test:test@localhost:5435/scratch" > test.env

	uv run --env-file="test.env" pytest


typecheck:
	uv run mypy

#
# UV installation
#
.PHONY: uv
uv:
	@ command -v uv >/dev/null 2>&1 || { echo "Installing uv..."; pip install --user uv; }

#
# Documentation
#
.PHONY: docs docs-view
docs: uv
	-rm -rf docs/build
	uv run --only-group docs make -C docs html

docs-view: docs
	python3 -m http.server -ddocs/build/html/

docs-check: docs
	uvx sphinx-lint --enable leaked-markup docs/build/html
