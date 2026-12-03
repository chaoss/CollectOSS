Testing
===============


CollectOSS aims to have a comprehensive set of tests to enable more rapid iteration and greater confidence that changes have not caused new breakage.


Types of Testing 
-----------------

The tests of the CollectOSS app fall into one of several general types.
* unit tests - standalone tests that are simple to run and test single units of functionality (often individual functions or classes)
* integration tests - small subsystem tests that require bringing up additional pieces, such as redis or a database, to perform the test
* end-to-end tests - complete system tests that require running everything

Unit Tests
~~~~~~~~~~~

Unit tests are implemented via pytest and tagged as ``unit`` to make them easy to run. They are self contained and only require python to run.

To run the unit tests, clone the CollectOSS repository and run ``uv run pytest``


Database Tests
~~~~~~~~~~~~~~~
Some functionality of the application requires a database to testo. These are also implemented via pytest and tagged as ``database``.
Because they require a databaset there is an extra step to run them locally.



To run the database-backed tests you will need to provide a database. 
It is strongly recommended to use a different database than your live application, since the tests create, drop, and truncate fairly often to maintain independence between tests.

If you do not already have a database for testing, there is a ``docker-compose.yml`` in the ``tests`` directory to help make this process easier.

To run this test database, run ``docker compose -f tests/docker-compose.yml up --wait -d`` from the root of the repository. This command will start a new postgres docker container in the background.
You will need to provide the URL to this test database when you run the tests so they can connect. If you are using the provided dockerfile, this URL should be ``postgresql+psycopg2://test:test@localhost:5435/scratch``


The full set of commands needed to run the database-backed tests locally are: 

.. code-block:: bash

    docker compose -f tests/docker-compose.yml up --wait -d
    echo "COLLECTOSS_TEST_DB=postgresql+psycopg2://test:test@localhost:5435/scratch" > test.env

    uv run --env-file="test.env" pytest

You may notice the ``uv run pytest`` part of the command is the same as the regular unit tests.
The Database tests rely on the `COLLECTOSS_TEST_DB` environment variable being present in order to run. If this variable is not present, tests requiring a database will be skipped automatically.

.. caution::

    The Database tests expect to run in an empty database. Do not point it at any database you care about because it will very likely delete data. Use of the provided container and connection string is strongly encouraged to avoid these risks.

If you want to run only the database-backed tests without running the regular tests as well, add ``-m database`` to the end of the pytest command (example: ``uv run pytest -m database``)


End to End (E2E) Tests
~~~~~~~~~~~~~~~~~~~~~~~

The end to end tests are currently run as part of a CI job in github actions that is run on pull request.

The main form of end to end test is the smoke test. This test brings up and runs the full container stack for three minutes.
A script monitors the output logs and looks for specific log statements that indicate that CollectOSS is coming up and behaving as expected.

Future end to end tests may also run CollectOSS to the point of fully collecting on some smaller repositories and validating that the database is as expected.


Test Coverage
-----------------

Coverage shows which lines and branches of the code are exercised by the tests, which helps identify the parts of CollectOSS that still need tests.
It is measured with `coverage.py <https://coverage.readthedocs.io/>`_ through the ``pytest-cov`` plugin.

Coverage is not measured by default because it slows the tests down a little. To measure it, add ``--cov`` to any pytest command:

.. code-block:: bash

    uv run pytest --cov

This prints a table of the files that are not fully covered. The ``skip_covered = true`` setting hides fully covered files from the text and HTML reports to keep the focus on gaps; they still count toward the totals and remain in the XML report sent to Codecov.
Use ``--cov-report=term-missing`` to also list the line numbers that were missed. To browse the results line by line instead, generate an HTML report and open ``htmlcov/index.html``:

.. code-block:: bash

    uv run pytest --cov --cov-report=html

The "Functional tests" workflow measures coverage on pull requests and pushes to ``main`` and ``release``. The matrix entry with ``publish_coverage: true`` writes the job summary, uploads the ``coverage-report`` artifact (XML and HTML), and sends coverage to `Codecov <https://app.codecov.io/gh/chaoss/CollectOSS>`_ for pull request comparisons and coverage history. Branch pushes provide the baseline for those comparisons after this workflow is merged.

Codecov uses GitHub's OpenID Connect (OIDC) authentication, with tokenless uploads for pull requests from public forks, so no ``CODECOV_TOKEN`` secret is needed. Coverage checks are informational, and upload errors do not fail the test job. No minimum coverage is enforced.

The coverage settings, such as which packages are measured, are in the ``[tool.coverage.*]`` sections of ``pyproject.toml``.


Testing Standards 
-----------------

Different parts of the CollectOSS codebase are held to different standards when it comes to how thoroughly changes are expected to be tested/validated before being allowed to merge.

An approximate, non-exhaustive list of the various levels of testing include:

* **Code Review** - only a code review is needed to make sure things look okay (spelling/grammar, formatting etc). Typically used for README changes or changes to other simple, non-functional text files in the repo
* **Sanity Check** - a simple, automated check, such as a build job, should be run to ensure that syntax is correct and that the changes aren't causing a build failure. Typically used for documentation (what you are reading now)
* **Automated Functional Test** - A more complex automated check, such as unit tests, integration tests, E2E smoke tests, etc should be run to ensure that CollectOSS can at least start up successfully with the new code. Typically used for trivial changes to subcomponents that already have automated tests
* **Manual Functional Test Procedure** - A set of pre-defined testing steps designed to exercise the specific code/problem being changed. This will usually be derived from the reproduction steps for the bug being solved or documented in the related issue/PR before testing so others can reproduce it. Typically used to test fixes for specific bugs
* **Full Collection Test** - The change should be built and run on a small instance (with relevant repos being added to the collection set if necessary) and the instance should be allowed to run to full collection (all collection stages for all repos marked as "success" in the ``collection_status`` operations table). Typically used for basic/generalized behavior changes
* **Difficult Repo Test** - Either the manual functional test or the full collection test can be made more "difficult" by including one or more known-difficult repositories, such as `chaoss/jank <https://github.com/chaoss/jank/>`_ (an artificial repo intended to contain a bunch of examples of problematic git data), or any other repo demonstrating a relevant and extreme/difficult scenario (huge overall size, huge commit count, 50-100k+ commits, etc). Typically used for parsing/performance tests
* **Stress/Scale Test** - the change should be run on an instance (likely pre-existing) with at least 10k diverse repositories for at least one or more full cycles of the collection interval (about 1-2 weeks) to ensure that nothing breaks under load or other scaling-related conditions. Typically used for performance issues, bugs unique to large scale repos, and code thats important enough to require testing on a wide range of different repositories.

Both the final merge decisions as well as decisions about which level of testing is appropriate for a given PR rests with the project maintainers.



If you have questions about testing in CollectOSS or would like to help please reach out via the `CHAOSS Slack <https://chaoss.community/kb-getting-started/>`_ (in the #wg-collectoss-8knot channel) or open an issue on GitHub_.

.. _GitHub: https://github.com/chaoss/collectoss/issues
