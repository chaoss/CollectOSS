#SPDX-License-Identifier: MIT
"""
CollectOSS library commands for controlling the backend components
"""
import resource
import os
import time
import subprocess
import click
import logging
import psutil
import signal
import uuid
import traceback
import requests
from redis.exceptions import ConnectionError as RedisConnectionError

from collectoss.application.environment import SystemEnv
from collectoss.tasks.start_tasks import collection_monitor, create_collection_status_records
from collectoss.tasks.git.facade_tasks import clone_repos
from collectoss.tasks.github.contributors import process_contributors
from collectoss.tasks.github.util.github_api_key_handler import GithubApiKeyHandler
from collectoss.tasks.gitlab.gitlab_api_key_handler import GitlabApiKeyHandler
from collectoss.tasks.data_analysis.contributor_breadth_worker.contributor_breadth_worker import contributor_breadth_model
from collectoss.application.db.models import UserRepo
from collectoss.application.db.session import DatabaseSession
from collectoss.application.logs import SystemLogger
from collectoss.application.service_manager import SystemServiceManager, cleanup_collection_status_and_rabbit, clean_collection_status
from collectoss.application.db.lib import get_value
from collectoss.application.cli import test_connection, test_db_connection, with_database, DatabaseContext
import sqlalchemy as s

from keyman.KeyClient import KeyClient, KeyPublisher

reset_logs = SystemEnv.get_bool("COLLECTOSS_RESET_LOGS", True)

logger = SystemLogger("collectoss", reset_logfiles=reset_logs).get_logger()

@click.group('server', short_help='Commands for controlling the backend API server & data collection workers')
@click.pass_context
def cli(ctx):
    ctx.obj = DatabaseContext()

def _setup_runtime(ctx, disable_collection, development, pidfile):
    """Initialize pidfile, signal handlers, file limits, and runtime environment variables."""
    with open(pidfile, "w") as pidfile_io:
        pidfile_io.write(str(os.getpid()))

    manager = SystemServiceManager(ctx, pidfile, disable_collection)

    # Register signal handlers for graceful shutdown
    signal.signal(signal.SIGTERM, manager.shutdown_signal_handler)
    signal.signal(signal.SIGINT, manager.shutdown_signal_handler)

    try:
        if SystemEnv.get('COLLECTOSS_DOCKER_DEPLOY') != "1":
            raise_open_file_limit(100000)
    except Exception as e:
        logger.error(
                    ''.join(traceback.format_exception(None, e, e.__traceback__)))

        logger.error("Failed to raise open file limit!")
        raise e

    if development:
        SystemEnv.set("COLLECTOSS_DEV", "1")
        logger.info("Starting in development mode")

    SystemEnv.set("COLLECTOSS_PIDFILE", pidfile)

    if disable_collection:
        SystemEnv.set("COLLECTOSS_DISABLE_COLLECTION", "1")

    return manager


def _start_webserver(host, port, development):
    """Start the Gunicorn API server and wait until /api responds."""
    try:
        gunicorn_location = os.getcwd() + "/collectoss/api/gunicorn_conf.py"
    except FileNotFoundError:
        logger.error("\n\nPlease run collectoss commands in the root directory\n\n")

    # Retrieve the log directory from the configuration or default to current directory
    log_dir = get_value("Logging", "logs_directory") or "."
    gunicorn_log_file = os.path.join(log_dir, "gunicorn.log")

    gunicorn_command = f"gunicorn -c {gunicorn_location} -b {host}:{port} collectoss.api.server:app --log-file {gunicorn_log_file}"
    server = subprocess.Popen(gunicorn_command.split(" "))

    logger.info("awaiting Gunicorn start")
    while not server.poll():
        try:
            api_response = requests.get(f"http://{host}:{port}/api")
        except requests.exceptions.ConnectionError:
            time.sleep(0.5)
            continue

        if not api_response.ok:
            logger.critical("Gunicorn failed to start or was not reachable. Exiting")
            exit(247)
        break
    else:
        logger.critical("Gunicorn was shut down abnormally. Exiting")
        exit(247)

    logger.info('Gunicorn webserver started...')
    logger.info(f'CollectOSS is running at: {"http" if development else "https"}://{host}:{port}')
    logger.info(f"The API is available at '{api_response.json()['route']}'")
    return server


def _remove_pidfile(pidfile):
    """Remove the pidfile if it still exists."""
    if os.path.exists(pidfile):
        try:
            os.unlink(pidfile)
        except OSError as e:
            logger.error(f"Could not remove pidfile {pidfile}: {e}")


def _wait_for_server(server, pidfile):
    """Block until the webserver exits and clean up the pidfile."""
    try:
        server.wait()
    except KeyboardInterrupt:
        # Signal handler will take care of cleanup
        pass
    finally:
        _remove_pidfile(pidfile)


def _start_celery_beat():
    """Clear any stale Celery beat schedule database and launch the beat process."""
    celery_beat_schedule_db = SystemEnv.get("CELERYBEAT_SCHEDULE_DB", "celerybeat-schedule.db")
    if os.path.exists(celery_beat_schedule_db):
        logger.info("Deleting old task schedule")
        os.remove(celery_beat_schedule_db)

    log_level = get_value("Logging", "log_level")
    celery_command = f"celery -A collectoss.tasks.init.celery_app.celery_app beat -l {log_level.lower()} -s {celery_beat_schedule_db}"
    return subprocess.Popen(celery_command.split(" "))


def _start_collection_services(ctx, manager):
    """Initialize KeyPublisher, publish API keys, reset collection state, and schedule initial tasks."""
    keypub = KeyPublisher()
    manager.keypub = keypub
    if SystemEnv.get('COLLECTOSS_DOCKER_DEPLOY') != "1":
        subprocess.Popen("python keyman/Orchestrator.py".split())

    # Wait for orchestrator startup
    if not keypub.wait(republish=True):
        logger.critical("Key orchestrator did not respond in time")
        return False

    # load keys
    ghkeyman = GithubApiKeyHandler(logger)
    glkeyman = GitlabApiKeyHandler(logger)

    for key in ghkeyman.keys:
        keypub.publish(key, "github_rest")
        keypub.publish(key, "github_graphql")
        keypub.publish(key, "github_search")

    for key in glkeyman.keys:
        keypub.publish(key, "gitlab_rest")

    with DatabaseSession(logger, engine=ctx.obj.engine) as session:
        clean_collection_status(session)
        assign_orphan_repos_to_default_user(session)

    create_collection_status_records.si().apply_async()
    time.sleep(3)

    # put contributor breadth back in. Not sure why it was commented out
    contributor_breadth_model.si().apply_async()

    # start cloning repos when collectoss starts
    clone_repos.si().apply_async()

    process_contributors.si().apply_async()

    collection_monitor.si().apply_async()
    return True


@cli.command("start")
@click.option("--disable-collection", is_flag=True, default=False, help="Turns off data collection workers")
@click.option("--development", is_flag=True, default=False, help="Enable development mode, implies --disable-collection")
@click.option("--pidfile", default="main.pid", help="File to store the controlling process ID in")
@click.option('--port')
@test_connection
@test_db_connection
@with_database
@click.pass_context
def start(ctx, disable_collection, development, pidfile, port):
    """Start CollectOSS's backend server."""
    manager = _setup_runtime(ctx, disable_collection, development, pidfile)

    host = get_value("Server", "host")
    if not port:
        port = get_value("Server", "port")
    SystemEnv.set("COLLECTOSS_PORT", str(port))

    # Start components independent of data collection (API server and frontend worker)
    server = _start_webserver(host, port, development)
    manager.server = server

    if disable_collection:
        manager.processes = start_celery_worker_processes((0, 0, 0), disable_collection=True)
        logger.info("Collection disabled")
        _wait_for_server(server, pidfile)
        return

    # Purge stale queues before starting collection workers so they do not consume old tasks
    cleanup_collection_status_and_rabbit(logger, ctx.obj.engine)

    core_worker_count = get_value("Celery", 'core_worker_count')
    secondary_worker_count = get_value("Celery", 'secondary_worker_count')
    facade_worker_count = get_value("Celery", 'facade_worker_count')
    manager.processes = start_celery_worker_processes(
        (core_worker_count, secondary_worker_count, facade_worker_count),
        disable_collection=False,
    )
    manager.celery_beat_process = _start_celery_beat()

    if not _start_collection_services(ctx, manager):
        _remove_pidfile(pidfile)
        return

    _wait_for_server(server, pidfile)

def start_celery_worker_processes(worker_counts: tuple[int, int, int], disable_collection=False):
    """
    Args:
        worker_counts (tuple): a tuple of three integers describing how many workers to use for core, secondary, and facade tasks
        disable_collection (bool, optional): whether to disable collection entirely and not schedule any actual task workers. Defaults to False.

    Returns:
        list: a list of the worker processes as executed by subprocess.Popen
    """

    #Calculate process scaling based on how much memory is available on the system in bytes.
    #Each celery process takes ~500MB or 500 * 1024^2 bytes

    process_list = []

    core_worker_count, secondary_worker_count, facade_worker_count = worker_counts

    sleep_time = 0
    
    frontend_worker = f"celery -A collectoss.tasks.init.celery_app.celery_app worker -l info --concurrency=1 -n frontend:{uuid.uuid4().hex}@%h -Q frontend"
    process_list.append(subprocess.Popen(frontend_worker.split(" ")))
    sleep_time += 6

    if not disable_collection:

        #2 processes are always reserved as a baseline.
        scheduling_worker = f"celery -A collectoss.tasks.init.celery_app.celery_app worker -l info --concurrency=2 -n scheduling:{uuid.uuid4().hex}@%h -Q scheduling"
        process_list.append(subprocess.Popen(scheduling_worker.split(" ")))
        sleep_time += 6
        logger.info(f"Starting core worker processes with concurrency={core_worker_count}")
        core_worker = f"celery -A collectoss.tasks.init.celery_app.celery_app worker -l info --concurrency={core_worker_count} -n core:{uuid.uuid4().hex}@%h"
        process_list.append(subprocess.Popen(core_worker.split(" ")))
        sleep_time += 6

        logger.info(f"Starting secondary worker processes with concurrency={secondary_worker_count}")
        secondary_worker = f"celery -A collectoss.tasks.init.celery_app.celery_app worker -l info --concurrency={secondary_worker_count} -n secondary:{uuid.uuid4().hex}@%h -Q secondary"
        process_list.append(subprocess.Popen(secondary_worker.split(" ")))
        sleep_time += 6

        logger.info(f"Starting facade worker processes with concurrency={facade_worker_count}")
        facade_worker = f"celery -A collectoss.tasks.init.celery_app.celery_app worker -l info --concurrency={facade_worker_count} -n facade:{uuid.uuid4().hex}@%h -Q facade"
        
        process_list.append(subprocess.Popen(facade_worker.split(" ")))
        sleep_time += 6

    time.sleep(sleep_time)

    return process_list


@cli.command('stop')
@test_connection
@test_db_connection
@with_database
@click.pass_context
def stop(ctx):
    """
    Sends SIGTERM to all CollectOSS server & worker processes
    """
    logger = logging.getLogger("collectoss.cli")

    stop_processes(signal.SIGTERM, logger, ctx.obj.engine)

@cli.command('stop-collection-blocking')
@test_connection
@test_db_connection
@with_database
@click.pass_context
def stop_collection(ctx):
    """
    Stop collection tasks if they are running, block until complete
    """
    processes = get_backend_processes()
    
    stopped = []
    
    p: psutil.Process
    for p in processes:
        if p.name() == "celery":
            stopped.append(p)
            p.terminate()
    
    if not len(stopped):
        logger.info("No collection processes found")
        return
    
    _, alive = psutil.wait_procs(stopped, 5,
                                 lambda p: logger.info(f"STOPPED: {p.pid}"))
    
    killed = []
    while True:
        for i in range(len(alive)):
            if alive[i].status() == psutil.STATUS_ZOMBIE:
                logger.info(f"KILLING ZOMBIE: {alive[i].pid}")
                alive[i].kill()
                killed.append(i)
            elif not alive[i].is_running():
                logger.info(f"STOPPED: {p.pid}")
                killed.append(i)
        
        for i in reversed(killed):
            alive.pop(i)
        
        if not len(alive):
            break
        
        logger.info(f"Waiting on [{', '.join(str(p.pid for p in alive))}]")
        time.sleep(0.5)
    
    cleanup_collection_status_and_rabbit(logger, ctx.obj.engine)

@cli.command('kill')
@test_connection
@test_db_connection
@with_database
@click.pass_context
def kill(ctx):
    """
    Sends SIGKILL to all CollectOSS server & worker processes
    """
    logger = logging.getLogger("collectoss.cli")
    stop_processes(signal.SIGKILL, logger, ctx.obj.engine)


def _has_collection_processes(backend_processes):
    """Return True if any running backend process is a collection worker or beat scheduler."""
    if SystemEnv.get_bool("COLLECTOSS_DISABLE_COLLECTION", False):
        return False

    for process in backend_processes:
        info = getattr(process, "info", None) or {}
        env = info.get("environ") or {}
        if env.get("COLLECTOSS_DISABLE_COLLECTION") == "1":
            continue

        cmdline_parts = [part.lower() for part in (info.get("cmdline") or [])]
        if any(
            part in ("beat", "scheduling", "secondary", "facade")
            or part.startswith(("core:", "scheduling:", "secondary:", "facade:"))
            for part in cmdline_parts
        ):
            return True

    return False


def stop_processes(signal, logger, engine):
    """
    Stops collectoss with the given signal, 
    and cleans up collection if it was running
    """

    backend_processes = get_backend_processes()

    _broadcast_signal_to_processes(backend_processes, broadcast_signal=signal, given_logger=logger)

    if _has_collection_processes(backend_processes):
        cleanup_collection_status_and_rabbit(logger, engine)


def assign_orphan_repos_to_default_user(session):
    query = s.sql.text("""
        SELECT repo_id FROM repo WHERE repo_id NOT IN (SELECT repo_id FROM operations.user_repos)
    """)

    repos = session.execute_sql(query).fetchall()

    for repo in repos:
        UserRepo.insert(session, repo[0],1)


@cli.command('export-env')
def export_env(config):
    """
    Exports your GitHub key and database credentials
    """

    export_file = open(SystemEnv.get('COLLECTOSS_EXPORT_FILE') or 'collectoss_export_env.sh', 'w+')
    export_file.write('#!/bin/bash')
    export_file.write('\n')
    env_file = open(SystemEnv.get('COLLECTOSS_ENV_FILE') or 'docker_env.txt', 'w+')

    for env_var in config.get_env_config().items():
        if "LOG" not in env_var[0]:
            logger.info(f"Exporting {env_var[0]}")
            export_file.write('export ' + env_var[0] + '="' + str(env_var[1]) + '"\n')
            env_file.write(env_var[0] + '=' + str(env_var[1]) + '\n')

    export_file.close()
    env_file.close()

@cli.command('repo-reset')
@test_connection
@test_db_connection
def repo_reset(backend_app):
    """
    Refresh repo collection to force data collection
    """
    backend_app.database.execute(s.sql.text("""
        UPDATE operations.collection_status 
        SET core_status='Pending',core_task_id = NULL, core_data_last_collected = NULL;

        UPDATE operations.collection_status 
        SET secondary_status='Pending',secondary_task_id = NULL, secondary_data_last_collected = NULL;

        UPDATE operations.collection_status 
        SET facade_status='Pending', facade_task_id=NULL, facade_data_last_collected = NULL;

        TRUNCATE data.commits CASCADE;
        """))

    logger.info("Repos successfully reset")

@cli.command('processes')
def processes():
    """
    Outputs the name/PID of all CollectOSS server & worker processes"""
    for process in get_backend_processes():
        logger.info(f"Found process {process.pid} [{process.name()}] -> Parent: {process.parent().pid}")

def get_backend_processes():
    process_list = []
    for process in psutil.process_iter(['cmdline', 'name', 'environ']):
        if process.info['cmdline'] is not None and process.info['environ'] is not None:
            try:
                if SystemEnv.get('VIRTUAL_ENV') in process.info['environ']['VIRTUAL_ENV'] and 'python' in ''.join(process.info['cmdline'][:]).lower():
                    if process.pid != os.getpid():
                        process_list.append(process)
            except (KeyError, FileNotFoundError):
                pass
    return process_list

def _broadcast_signal_to_processes(processes, broadcast_signal=signal.SIGTERM, given_logger=None):
    if given_logger is None:
        _logger = logger
    else:
        _logger = given_logger
    for process in processes:
        if process.pid != os.getpid():
            logger.info(f"Stopping process {process.pid}")
            try:
                process.send_signal(broadcast_signal)
            except psutil.NoSuchProcess:
                pass


def raise_open_file_limit(num_files):
    """
    sets number of open files soft limit 
    """
    current_soft, current_hard = resource.getrlimit(resource.RLIMIT_NOFILE)

    # if soft is already greater than the requested amount then don't change it
    if current_soft > num_files:
        return

    # if the requested amount is greater than the hard limit then set the hard limit to the num_files value
    if current_hard <= num_files:
        current_hard = num_files

    resource.setrlimit(resource.RLIMIT_NOFILE, (num_files, current_hard))

    return
