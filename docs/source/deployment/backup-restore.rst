Backing Up and Restoring CollectOSS
===================================

This page describes how to back up a CollectOSS deployment and how to restore
it, either onto a fresh install or over an existing one. The section
`How this procedure was tested`_ at the end lists which steps were run and
which were not.

.. warning::

   Both procedures need downtime. CollectOSS must be stopped while the backup
   is taken, so the dump is consistent and no collection task writes to the
   database halfway through. A restore replaces the whole database, so any
   data collected after the backup was taken is lost.

What to back up
---------------

**The PostgreSQL database.** This holds everything CollectOSS collects, and
also the state CollectOSS needs to run:

- the runtime configuration (the ``operations.config`` table),
- the forge API keys loaded into keyman at startup
  (``operations.worker_oauth``),
- users, repo groups, and collection status,
- the schema version (``public.alembic_version``).

Older releases name these schemas ``augur_operations`` and ``augur_data``;
the migrations rename them to ``operations`` and ``data``.

**The environment.** The ``.env`` file (or however you set environment
variables) holds the database user and password, the RabbitMQ credentials, and
the GitHub and GitLab API keys. Without it you cannot reconnect to the
restored database.

**The** ``config`` **and** ``facade`` **volumes** of the ``core`` service
(Docker Compose setup):

- ``/config`` holds ``config.yml``, and ``collectoss.json`` if you use one.
- ``/facade`` holds the git clones of every collected repository. The
  database records which repositories facade has already cloned, so restoring
  the database without this volume leaves those records pointing at clones
  that do not exist. This volume can be very large.

For a bare-metal install, the equivalents are the directories named by
``CONFIG_DATADIR`` and ``COLLECTOSS_FACADE_REPO_DIRECTORY``.

.. warning::

   The backup contains secrets: the ``.env`` file, the API keys in the
   database, and ``/facade/.git-credentials``. Store it as securely as the
   deployment itself.

**What does not need a backup:**

- Redis and RabbitMQ. In ``docker-compose.yml`` neither has a volume, so
  their contents are already lost whenever their containers are recreated.
  ``collectoss backend start`` publishes the API keys to keyman again each
  time it starts.
- The ``cache`` and ``augur_logs`` volumes.

Dump format
-----------

These instructions use the PostgreSQL *custom* format (``pg_dump -Fc``):

- It is compressed, which matters for a database of this size.
- It can be written to standard output, so it works through
  ``docker compose exec`` without mounting a host directory into the
  database container.
- ``pg_restore --list`` can read it, which gives you a quick check that a
  backup file is complete before you rely on it.
- ``pg_restore`` can restore it in parallel (``-j``) and can restore single
  tables if you only need part of it.

The *directory* format (``-Fd``) can also dump in parallel, but it cannot be
written to standard output. A plain SQL dump cannot be checked with
``pg_restore --list`` and cannot be restored in parallel.

Use a ``pg_dump`` and ``pg_restore`` whose major version is at least the
version of the PostgreSQL server (16 in the Docker Compose setup).

Taking a backup
---------------

Docker Compose
^^^^^^^^^^^^^^

Run these commands from the directory that holds ``docker-compose.yml``. The
commands use the default database user ``augur``; if you set
``COLLECTOSS_DB_USER``, use that name instead. The database name is
``augur`` in ``docker-compose.yml``.

1. Record row counts, so you can check the restore later. ``row-counts.sql``
   is the query in `Checking the restore`_:

   .. code-block:: bash

      docker compose exec -T database psql -U augur -d augur -tA \
         < row-counts.sql > counts-before.txt

2. Stop the services that write to the database, leaving ``database``
   running. If you enabled ``flower``, stop it too:

   .. code-block:: bash

      docker compose stop core keyman

3. Dump the database. The ``-T`` flag is required: without it Docker
   allocates a terminal, which corrupts the binary dump:

   .. code-block:: bash

      docker compose exec -T database pg_dump -U augur -d augur -Fc \
         > collectoss-$(date +%F).dump

4. Check that the dump can be read:

   .. code-block:: bash

      docker compose exec -T database pg_restore --list \
         < collectoss-$(date +%F).dump | head

   This prints the dump's header (database name, dump time, number of
   entries). An error here means the file is incomplete.

5. Archive the ``config`` and ``facade`` volumes. This reads them through the
   stopped ``core`` container, so it does not depend on the volume names:

   .. code-block:: bash

      docker run --rm --volumes-from "$(docker compose ps -aq core)" \
         -v "$PWD":/backup alpine \
         tar czf /backup/collectoss-volumes-$(date +%F).tgz /config /facade

6. Copy your ``.env`` file next to the dump.

7. Start the services again:

   .. code-block:: bash

      docker compose start keyman core

Bare metal
^^^^^^^^^^

1. Stop CollectOSS:

   .. code-block:: bash

      collectoss backend stop

   .. note:: This step has not been tested.

2. Dump the database. Use the host, port, user, and database name from your
   ``COLLECTOSS_DB`` connection string:

   .. code-block:: bash

      pg_dump -h localhost -p 5432 -U augur -d augur -Fc \
         -f collectoss-$(date +%F).dump

3. Check the dump:

   .. code-block:: bash

      pg_restore --list collectoss-$(date +%F).dump | head

4. Copy your environment settings and the ``CONFIG_DATADIR`` and
   ``COLLECTOSS_FACADE_REPO_DIRECTORY`` directories next to the dump.

5. Start CollectOSS again.

Restoring
---------

A restore drops the database and creates it again empty, then loads the dump
into it. This is the same whether you restore over an existing deployment or
onto a fresh one.

On a fresh Docker Compose deployment the database is not empty: the
``database`` image creates the CollectOSS schema the first time it starts
with an empty volume. Restoring a dump on top of that schema fails with
``schema "spdx" already exists``, which is why the steps below drop the
database first.

.. warning::

   Dropping the database deletes it. Check the dump with
   ``pg_restore --list`` (step 4 of the backup) before you drop anything.

Docker Compose
^^^^^^^^^^^^^^

The examples restore a dump named ``collectoss-2026-01-31.dump``; use the
name of your own file.

1. If this is a fresh deployment, put your ``.env`` file in place, then
   create the containers and volumes without starting CollectOSS, and start
   only the database:

   .. code-block:: bash

      docker compose up --no-start
      docker compose start database

   If you are restoring over an existing deployment, stop the services that
   use the database instead:

   .. code-block:: bash

      docker compose stop core keyman

2. Drop the database and create it again, owned by the CollectOSS user.
   ``--force`` closes any sessions still connected to it:

   .. code-block:: bash

      docker compose exec -T database dropdb -U augur --force augur
      docker compose exec -T database createdb -U augur -O augur augur

3. Load the dump:

   .. code-block:: bash

      docker compose exec -T database pg_restore -U augur -d augur \
         --exit-on-error < collectoss-2026-01-31.dump

4. Restore the ``config`` and ``facade`` volumes:

   .. code-block:: bash

      docker run --rm --volumes-from "$(docker compose ps -aq core)" \
         -v "$PWD":/backup alpine \
         tar xzf /backup/collectoss-volumes-2026-01-31.tgz -C /

5. Compare row counts (see `Checking the restore`_), then start everything:

   .. code-block:: bash

      docker compose up -d

Bare metal
^^^^^^^^^^

1. Stop CollectOSS (``collectoss backend stop``).

   .. note:: This step has not been tested.

2. Drop the database and create it again. Connect as a user that is allowed
   to create databases:

   .. code-block:: bash

      dropdb -h localhost -U augur --force augur
      createdb -h localhost -U augur -O augur augur

3. Load the dump:

   .. code-block:: bash

      pg_restore -h localhost -U augur -d augur --exit-on-error \
         collectoss-2026-01-31.dump

4. Put back your environment settings and the ``CONFIG_DATADIR`` and
   ``COLLECTOSS_FACADE_REPO_DIRECTORY`` directories.

5. Compare row counts (see `Checking the restore`_), then start CollectOSS.

Roles and ownership
^^^^^^^^^^^^^^^^^^^

A dump records the owner of every schema, table, and function (``augur`` by
default). ``pg_restore`` sets those owners again, so the role must exist on
the server you restore into. If it does not, for example because the new
deployment uses a different ``COLLECTOSS_DB_USER``, the restore stops with
``role "augur" does not exist``.

To restore into a different role, skip the recorded owners and privileges so
the objects are owned by the user running the restore. For a user and
database named ``collectoss``:

.. code-block:: bash

   docker compose exec -T database pg_restore -U collectoss -d collectoss \
      --no-owner --no-privileges --exit-on-error < collectoss-2026-01-31.dump

Schema version after a restore
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The dump includes ``public.alembic_version``, so the restored database keeps
the schema version it had when it was backed up. When the ``core`` container
starts, it runs ``alembic upgrade head``:

- If you restore a backup from an older CollectOSS release into a newer
  release, the missing migrations run at startup.
- If you restore a backup into an *older* release than the one that made
  it, the database is on a revision that release does not know, and the
  migration step fails. Run the release that made the backup (or a newer
  one). This is why the :doc:`production` page recommends pinning image
  versions.

  .. note:: Restoring into an older release has not been tested.

To print the schema version:

.. code-block:: bash

   docker compose exec core collectoss db print-db-version

Checking the restore
--------------------

Save this query as ``row-counts.sql``. It prints the exact number of rows in
every table:

.. code-block:: sql

   SELECT table_schema || '.' || table_name || ' ' ||
          (xpath('/row/c/text()',
                 query_to_xml(format('SELECT count(*) AS c FROM %I.%I',
                                     table_schema, table_name),
                              false, true, '')))[1]::text
   FROM information_schema.tables
   WHERE table_type = 'BASE TABLE'
     AND table_schema NOT IN ('pg_catalog', 'information_schema')
   ORDER BY 1;

Run it before the backup (step 1 of the backup) and again after the restore,
before starting ``core``:

.. code-block:: bash

   docker compose exec -T database psql -U augur -d augur -tA \
      < row-counts.sql > counts-after.txt
   diff counts-before.txt counts-after.txt

No output from ``diff`` means every table has the same number of rows as when
the backup was taken. Compare before ``core`` starts, because startup
migrations and collection change some counts.

Then start the services and check that:

- ``docker compose ps`` shows every service running, and
  ``docker compose logs core`` shows no database connection errors;
- ``collectoss db print-db-version`` prints the expected revision;
- the API lists your repo groups:

  .. code-block:: bash

     curl http://localhost:5002/api/unstable/repo-groups

Rolling back
------------

If a restore fails partway, the database is incomplete; do not start
CollectOSS on it. Fix the cause (usually a missing role, see
`Roles and ownership`_), then repeat the restore from step 2: dropping the
database again clears the partial load.

To return to the state before the restore, take a backup of the current
database first (see `Taking a backup`_), and restore that one if you need to
go back.

How this procedure was tested
-----------------------------

The Docker Compose steps were run on a stack built from ``main`` with
``docker compose build`` (PostgreSQL 16.16, schema revision 47), after adding
a repo group with ``collectoss db add-repo-groups`` and a marker file to each
of the ``config`` and ``facade`` volumes.

Tested:

- Every Docker Compose backup step. ``pg_restore --list`` read the dump.
- Restore over an existing deployment, after adding a repo group that was not
  in the backup. Row counts matched, the extra repo group was gone,
  ``print-db-version`` printed ``47 (head)``, and the API listed the restored
  repo groups.
- Restore onto a fresh deployment, after ``docker compose down -v``. The
  fresh volume held the image's schema at revision 28 before the restore.
  Row counts matched, and both marker files came back.
- Restoring onto the image's schema without dropping the database first:
  it fails with ``schema "spdx" already exists``.
- Roles and ownership, in a separate ``postgres:16`` container whose only
  role was ``collectoss``. Without ``--no-owner`` the restore stopped with
  ``role "augur" does not exist``. After dropping and creating the database
  again, the restore with ``--no-owner --no-privileges`` succeeded, every
  table was owned by ``collectoss``, and row counts matched. This also
  covers the rollback note above.
- Restoring a revision 28 dump: ``core`` ran migrations 28 to 47 at startup.
- The bare-metal ``pg_dump``, ``pg_restore --list``, ``dropdb``,
  ``createdb``, and ``pg_restore`` commands, using PostgreSQL 16 client tools
  on the host against the database container's published port. Row counts
  matched.

Not tested:

- ``collectoss backend stop`` and starting CollectOSS on a bare-metal install,
  and a PostgreSQL server installed directly on the host.
- Restoring a backup into an older CollectOSS release.
- The ``flower`` service, which is commented out in ``docker-compose.yml``.
