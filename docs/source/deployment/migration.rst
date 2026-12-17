Migration
=========

This page covers migration tasks for existing CollectOSS deployments.

Renaming the Database
---------------------

If you need to rename the PostgreSQL database itself (for example, when
migrating away from the legacy ``augur`` name), the rename has to be done
while no CollectOSS services are connected to it, and every service's
configuration has to be updated before they are started again.

.. warning::

   Between the rename and the configuration update, services that try to
   connect with the old database name will fail. Plan for downtime, and
   take a backup first so you can roll back if anything goes wrong.

1. Stop the services that connect to the database (``core``, ``keyman``,
   and ``flower``), leaving the ``database`` service running:

   .. code-block:: bash

      docker compose stop core keyman flower

2. Take a backup of the database before changing anything:

   .. code-block:: bash

      docker compose exec database pg_dump -U augur augur > backup.sql

3. Connect to PostgreSQL as a superuser, using a different database
   (such as ``postgres``) as the connection target. You cannot rename a
   database while you are connected to it:

   .. code-block:: bash

      docker compose exec database psql -U augur -d postgres

4. Make sure no other sessions are connected to the database being
   renamed. ``ALTER DATABASE ... RENAME TO`` fails while sessions are
   open; if any remain, terminate them:

   .. code-block:: sql

      SELECT pg_terminate_backend(pid)
      FROM pg_stat_activity
      WHERE datname = 'augur' AND pid <> pg_backend_pid();

5. Rename the database:

   .. code-block:: sql

      ALTER DATABASE augur RENAME TO collectoss;

6. Exit ``psql`` and update the configuration in ``.env`` so services
   use the new name. Both variables have to change:

   .. code-block:: bash

      COLLECTOSS_DB_NAME=collectoss
      COLLECTOSS_DB=postgresql+psycopg2://augur:password@database:5432/collectoss

   Keep the username, password, host, and port from your existing
   values; only the database name at the end of the connection string
   changes.

7. Start the services again:

   .. code-block:: bash

      docker compose up -d

8. Verify the deployment is healthy: check ``docker compose ps`` and
   the logs of the ``core`` service for database connection errors, and
   confirm the API responds as expected.

To roll back, repeat the same process in reverse: stop the connected
services, rename the database back with
``ALTER DATABASE collectoss RENAME TO augur;``, restore the old values
in ``.env``, and start the services again. If the rename itself fails
partway, restore from the backup taken in step 2.
