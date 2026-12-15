Running CollectOSS in Production
================================

This page collects practical tips, configuration notes, and important considerations
for deploying CollectOSS in a production environment. This is a reference to help
configure CollectOSS effectively.


A reference production deployment is managed with Ansible and Docker Compose; see
the `public-ansible repository <https://github.com/oss-aspen/public-ansible>`_ for a
complete, working example of everything described below. This reference deployment uses
Debian 12 as a base OS image.

Architecture
------------

A production deployment runs CollectOSS as a Docker Compose stack of six services:

- ``database`` — PostgreSQL 16. Holds all collected data.
- ``redis`` — Used for caching and key management.
- ``keyman`` — Manages API keys. Runs as a non-root user.
- ``rabbitmq`` — Message broker for Celery tasks.
- ``core`` — The main CollectOSS application and API (port 5000).
- ``flower`` — Celery task monitoring dashboard (port 5555).

All services use ``restart: unless-stopped``. The ``core`` service is started only
after the database and rabbitmq pass their healthchecks.

.. note::
   RabbitMQ's ``consumer_timeout`` is disabled in production, because collection
   tasks can run for longer than the default timeout allows.

Version pinning
---------------

It is recommended to pin a specific release rather than running ``latest``, so deployments are
repeatable and rollbacks are possible. Images are published to
``ghcr.io/chaoss/collectoss`` and ``ghcr.io/chaoss/collectoss-keyman``:

.. code-block:: yaml

   image: ghcr.io/chaoss/collectoss:v1.0.0

Environment Variables
---------------------

CollectOSS uses several environment variables in production. Make sure to configure
the ones relevant to your deployment:

Database
^^^^^^^^

- ``COLLECTOSS_DB`` : Full SQLAlchemy connection string for PostgreSQL
- ``COLLECTOSS_DB_NAME`` : Database name (also used by the PostgreSQL container)
- ``COLLECTOSS_DB_USER`` : Database user (also used by the PostgreSQL container)
- ``COLLECTOSS_DB_PASSWORD`` : Database password (also used by the PostgreSQL container)

``COLLECTOSS_DB`` must be a complete connection URL, not a bare database name:

.. code-block:: bash

   export COLLECTOSS_DB=postgresql+psycopg2://user:password@database:5432/collectoss


.. note:: CollectOSS versions 1.1 and earlier initialize the database by replaying historical migrations, some of which
    expect that the database username be `augur`. 

Message broker and cache
^^^^^^^^^^^^^^^^^^^^^^^^

- ``REDIS_CONN_STRING`` : Redis connection string (e.g. ``redis://redis:6379``)
- ``RABBITMQ_CONN_STRING`` : AMQP connection string, including vhost
- ``COLLECTOSS_RABBITMQ_USERNAME`` : RabbitMQ user (also used by the RabbitMQ container)
- ``COLLECTOSS_RABBITMQ_PASSWORD`` : RabbitMQ password (also used by the RabbitMQ container)
- ``COLLECTOSS_RABBITMQ_VHOST`` : RabbitMQ vhost

API credentials
^^^^^^^^^^^^^^^

- ``COLLECTOSS_GITHUB_USERNAME`` / ``COLLECTOSS_GITHUB_API_KEY``
- ``COLLECTOSS_GITLAB_USERNAME`` / ``COLLECTOSS_GITLAB_API_KEY``

Storage and logging
^^^^^^^^^^^^^^^^^^^

- ``CONFIG_DATADIR`` : Directory containing ``collectoss.json`` (see below)
- ``CACHE_DATADIR`` : Directory for cached data
- ``CACHE_LOCKDIR`` : Directory for cache lock files
- ``COLLECTOSS_LOGS_DIRECTORY`` : Where application logs are written
- ``COLLECTOSS_RESET_LOGS`` : See below
- ``COLLECTOSS_DOCKER_DEPLOY`` : Set to ``1`` when running under Docker Compose
- ``COLLECTOSS_FLAGS`` : Comma-separated feature flags

Timezone
^^^^^^^^

The ``collectoss github api-keys`` command formats key expiry times with
``datetime.astimezone()``, so the displayed timezone follows the environment of
the container that runs the command. A container using Docker's default UTC
setting prints UTC even when the host uses a different timezone.

To show host-local times, set ``TZ`` for the services whose CLI output you read:

.. code-block:: yaml

   services:
     core:
       environment:
         TZ: Asia/Jakarta

Alternatively, pass the host timezone files into the container:

.. code-block:: yaml

   services:
     core:
       volumes:
         - /etc/timezone:/etc/timezone:ro
         - /etc/localtime:/etc/localtime:ro

Use one of these approaches and apply it consistently to every service that
runs the CLI. The ``TZ`` variable and the bind mounts solve the same problem, so
setting both is unnecessary.

On macOS and Windows Docker hosts, prefer ``TZ``, because the bind mount paths
above are Linux specific. macOS has ``/etc/localtime`` but no ``/etc/timezone``,
so mount only ``/etc/localtime`` if you need a bind mount. Windows hosts have
neither path, so use ``TZ`` or mount a zoneinfo file from a Windows host path
onto ``/etc/localtime`` in the container.

COLLECTOSS_RESET_LOGS
---------------------

**Description:**
Controls whether CollectOSS resets its log files every time the server starts.

**Type:**
boolean

**Default:**
``True`` — CollectOSS clears old logs at startup.

**Notes:**
Production deployments should set this to ``False`` so logs survive restarts, and
instead handle rotation externally (for example, via Docker's ``json-file`` log
driver with ``max-size`` and ``max-file`` options). Combine with
``COLLECTOSS_LOGS_DIRECTORY`` to place logs on a dedicated volume.

**Usage Example:**

.. code-block:: bash

   export COLLECTOSS_RESET_LOGS=False

Configuration File
------------------

Most runtime behavior is configured through a ``collectoss.json`` file placed in the
directory pointed to by ``CONFIG_DATADIR``. Notable sections:

- ``Server`` — API host, port, and number of workers
- ``Celery`` — worker counts for core, secondary, and facade tasks
- ``Tasks`` — collection intervals (in days) for each task group
- ``Facade`` — facade behavior flags (multithreading, cache rebuilds, repo pulls)
- ``Task_Routine`` — which collection phases are enabled

Database Considerations
-----------------------

**Shutdown time:** with a large database, PostgreSQL can take a long time to shut
down cleanly. Set a generous ``stop_grace_period`` on the database container
(30 minutes in the reference deployment) and a matching ``shutdown-timeout`` in
the Docker daemon configuration.

**Storage:** keep PostgreSQL data on a dedicated volume, and maintain ample free
space — checkpointing and backup activity during collection can generate large
amounts of WAL. The reference deployment keeps 500 GB of headroom on the data
volume.

Host-Level Configuration
------------------------

- **Docker log rotation:** configure the ``json-file`` log driver with
  ``max-size`` and ``max-file`` limits so container logs cannot fill the disk.
- **Monitoring:** expose Docker daemon metrics (``metrics-addr``) and install
  ``prometheus-node-exporter`` for host metrics. Flower (port 5555) provides
  visibility into Celery task queues.

Related Resources
-----------------

- `CollectOSS v1.0 Migration Guide <https://github.com/chaoss/CollectOSS/wiki/Migration-Guide>`_
- `CollectOSS Utilities <https://github.com/chaoss/collectoss-utilities>`_ repo for one-off data migrations and fix scripts that may help older instances.
- `CollectOSS Monitoring Grafana Stack <https://github.com/chaoss/collectoss-monitoring>`_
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

