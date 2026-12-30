import logging
from collectoss.tasks.git.scc_value_tasks.core import value_model
from collectoss.tasks.init.celery_app import celery_app as celery
from collectoss.tasks.init.celery_app import FacadeRepoCollectionTask


@celery.task(base=FacadeRepoCollectionTask)
def process_scc_value_metrics(repo_git):

    logger = logging.getLogger(process_scc_value_metrics.__name__)

    value_model(logger,repo_git,)