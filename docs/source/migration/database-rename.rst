Renaming the Database
=====================

If you need to rename the PostgreSQL database itself (for example, when
migrating away from a legacy database name), the rename has to be done
while no CollectOSS services are connected to it, and every service's
configuration has to be updated before they are started again.

In the examples below, ``<old_name>`` is the current database name,
``<new_name>`` is the name you are renaming it to, and ``<username>`` is
the database user from your existing configuration.

.. warning::

   Between the rename and the configuration update, services that try to
   connect with the old database name will fail. Plan for downtime.

1. Stop the services that connect to the database (``core`` and
   ``keyman``, and ``flower`` only if Flower is enabled in your
   deployment; it is disabled in the default Compose configuration),
   leaving the ``database`` service running:

   .. code-block:: bash

      docker compose stop core keyman

   Add ``flower`` to the command above if Flower is enabled in your
   deployment.

2. Connect to PostgreSQL as a superuser, using a different database
   (such as ``postgres``) as the connection target. You cannot rename a
   database while you are connected to it:

   .. code-block:: bash

      docker compose exec database psql -U <username> -d postgres

3. Make sure no other sessions are connected to the database being
   renamed. ``ALTER DATABASE ... RENAME TO`` fails while sessions are
   open; if any remain, terminate them:

   .. code-block:: sql

      SELECT pg_terminate_backend(pid)
      FROM pg_stat_activity
      WHERE datname = '<old_name>' AND pid <> pg_backend_pid();

4. Rename the database:

   .. code-block:: sql

      ALTER DATABASE <old_name> RENAME TO <new_name>;

5. Exit ``psql`` and update the configuration in ``.env`` so services
   use the new name. Both variables have to change:

   .. code-block:: bash

      COLLECTOSS_DB_NAME=<new_name>
      COLLECTOSS_DB=postgresql+psycopg2://<username>:password@database:5432/<new_name>

   Keep the username, password, host, and port from your existing
   values; only the database name at the end of the connection string
   changes.

   The stock ``docker-compose.yml`` builds the ``core`` service's
   ``COLLECTOSS_DB`` with ``/<old_name>`` as the final path segment
   rather than interpolating ``COLLECTOSS_DB_NAME``, so update that
   value in ``docker-compose.yml`` (or an override) to end with
   ``/<new_name>`` as well. Updating ``.env`` alone may leave ``core``
   connecting to the old database.

6. Before restarting, verify the effective configuration:

   .. code-block:: bash

      docker compose config

   Confirm that the effective ``COLLECTOSS_DB`` for the ``core``
   service ends with ``/<new_name>`` and no longer points at
   ``/<old_name>``.

7. Start the services again:

   .. code-block:: bash

      docker compose up -d

8. Verify the deployment is healthy: check ``docker compose ps`` and
   the logs of the ``core`` service for database connection errors, and
   confirm the API responds as expected.

To roll back, repeat the same process in reverse: stop the connected
services, rename the database back with
``ALTER DATABASE <new_name> RENAME TO <old_name>;``, restore the old
values in ``.env`` and ``docker-compose.yml`` (or your override), and
start the services again.
