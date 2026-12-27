import logging
from datetime import datetime, timedelta, timezone

from collectoss.tasks.github.pull_requests.core import extract_data_from_pr_list
from collectoss.tasks.init.celery_app import celery_app as celery
from collectoss.tasks.init.celery_app import CoreRepoCollectionTask, SecondaryRepoCollectionTask
from collectoss.application.db.data_parse import *
from collectoss.tasks.github.util.github_data_access import GithubDataAccess, UrlNotFoundException
from collectoss.tasks.util.worker_util import remove_duplicate_dicts
from collectoss.tasks.github.util.util import add_key_value_pair_to_dicts, get_owner_repo
from collectoss.application.db.models import PullRequest, Message, PullRequestReview, PullRequestLabel, PullRequestReviewer, PullRequestMeta, PullRequestAssignee, PullRequestReviewMessageRef, Contributor, Repo
from collectoss.tasks.github.util.github_task_session import GithubTaskManifest
from collectoss.tasks.github.util.github_random_key_auth import GithubRandomKeyAuth
from collectoss.application.db.lib import get_repo_by_repo_git, bulk_insert_dicts, get_pull_request_reviews_by_repo_id, batch_insert_contributors, get_batch_size
from collectoss.application.db.util import execute_session_query
from ..messages import process_github_comment_contributors
from collectoss.application.db.lib import get_secondary_data_last_collected, get_updated_prs, get_core_data_last_collected

from typing import List



platform_id = 1

@celery.task(base=CoreRepoCollectionTask)
def collect_pull_requests(repo_git: str, full_collection: bool) -> int:

    logger = logging.getLogger(collect_pull_requests.__name__)

    with GithubTaskManifest(logger) as manifest:

        db_session = manifest.db_session

        repo_id = db_session.session.query(Repo).filter(
        Repo.repo_git == repo_git).one().repo_id

        owner, repo = get_owner_repo(repo_git)

        if full_collection:
            core_data_last_collected = None
        else:
            # subtract 2 days to ensure all data is collected 
            core_data_last_collected = (get_core_data_last_collected(repo_id) - timedelta(days=2)).replace(tzinfo=timezone.utc)

        pr_batch_size = get_batch_size()

        task_name = f"{owner}/{repo}: Github Pr task"
        total_count = process_pull_request_batches(
            retrieve_all_pr_data(repo_git, logger, manifest.key_auth, core_data_last_collected),
            pr_batch_size,
            lambda batch: process_pull_requests(batch, task_name, repo_id, logger, db_session),
            logger,
        )

        if total_count == 0:
            logger.debug(f"{owner}/{repo} has no pull requests")
            return 0

        return total_count
        
        
    
def process_pull_request_batches(pull_requests, batch_size, process_batch, logger) -> int:
    """
    Process pull requests in batches and count the ones that were stored.

    Arguments:
        pull_requests: iterable of pr endpoint data
        batch_size: number of pull requests to process at once
        process_batch: called with each batch; returns False when the batch
            could not be stored
        logger: logging object

    Returns:
        The number of pull requests in the batches that were stored. A batch
        that could not be stored is not counted.
    """
    total_count = 0
    batch = []

    def flush():
        nonlocal total_count
        if process_batch(batch):
            total_count += len(batch)
        else:
            logger.warning(f"Could not store a batch of {len(batch)} pull requests, so they are not counted")
        batch.clear()

    for pr in pull_requests:
        batch.append(pr)
        if len(batch) >= batch_size:
            flush()

    if batch:
        flush()

    return total_count


# TODO: Rename pull_request_reviewers table to pull_request_requested_reviewers
# TODO: Fix column names in pull request labels table
def retrieve_all_pr_data(repo_git: str, logger, key_auth, since): #-> Generator[List[Dict]]:

    owner, repo = get_owner_repo(repo_git)

    logger.debug(f"Collecting pull requests for {owner}/{repo}")

    github_data_access = GithubDataAccess(key_auth, logger)

    search_args = {"state": "all", "direction": "desc", "sort": "updated"}
    url = github_data_access.endpoint_url(f"repos/{owner}/{repo}/pulls", search_args)

    if not github_data_access.check_prs_enabled(owner, repo):
        logger.info(f"{owner}/{repo}: Pull requests appear to be disabled for this repo. Skipping.")
        return

    num_pages = github_data_access.get_resource_page_count(url)

    logger.debug(f"{owner}/{repo}: Retrieving {num_pages} pages of pull requests")

    # returns a generator so this method can be used by doing for x in retrieve_all_pr_data()

    for pr in github_data_access.paginate_resource(url):

        yield pr

        # return if last pr on the page was updated before the since date
        if since and datetime.fromisoformat(pr["updated_at"].replace("Z", "+00:00")).replace(tzinfo=timezone.utc) < since:
            return 

def process_pull_requests(pull_requests, task_name, repo_id, logger, db_session):
    """
    Parse and insert all retrieved PR data.

    Arguments:
        pull_requests: List of paginated pr endpoint data
        task_name: Name of the calling task and the repo
        repo_id: collectoss id for the repository
        logger: logging object
        db_session: sqlalchemy db object

    Returns:
        False when the pull requests could not be inserted, otherwise True.
    """
    tool_source = "Pr Task"
    tool_version = "2.0"
    data_source = "Github API"

    pr_dicts, pr_mapping_data, pr_numbers, contributors = extract_data_from_pr_list(pull_requests, repo_id, tool_source, tool_version, data_source)

    # remove duplicate contributors before inserting
    contributors = remove_duplicate_dicts(contributors)

    # insert contributors from these prs
    logger.info(f"{task_name}: Inserting {len(contributors)} contributors")
    db_session.insert_data(contributors, Contributor, ["cntrb_id"])


    # insert the prs into the pull_requests table. 
    # pr_urls are gloablly unique across github so we are using it to determine whether a pull_request we collected is already in the table
    # specified in pr_return_columns is the columns of data we want returned. This data will return in this form; {"pr_url": url, "pull_request_id": id}
    logger.info(f"{task_name}: Inserting prs of length: {len(pr_dicts)}")
    pr_natural_keys = ["repo_id", "pr_src_id"]
    pr_return_columns = ["pull_request_id", "pr_url"]
    pr_string_fields = ["pr_src_title", "pr_body"]
    if not pr_dicts:
        # insert_data returns None for empty data too, which is not a failure.
        return True

    pr_return_data = db_session.insert_data(pr_dicts, PullRequest, pr_natural_keys, 
                            return_columns=pr_return_columns, string_fields=pr_string_fields)

    if pr_return_data is None:
        # insert_data gave up, for instance after running out of deadlock retries.
        logger.error(f"{task_name}: Failed to insert {len(pr_dicts)} prs")
        return False


    # loop through the pr_return_data (which is a list of pr_urls 
    # and pull_request_id in dicts) so we can find the labels, 
    # assignees, reviewers, and assignees that match the pr
    pr_label_dicts = []
    pr_assignee_dicts = []
    pr_reviewer_dicts = []
    pr_metadata_dicts = []
    for data in pr_return_data:

        pr_url = data["pr_url"]
        pull_request_id = data["pull_request_id"]

        try:
            other_pr_data = pr_mapping_data[pr_url]
        except KeyError as e:
            logger.info(f"Cold not find other pr data. This should never happen. Error: {e}")


        # add the pull_request_id to the labels, assignees, reviewers, or metadata then add them to a list of dicts that will be inserted soon
        dict_key = "pull_request_id"
        pr_label_dicts += add_key_value_pair_to_dicts(other_pr_data["labels"], dict_key, pull_request_id)
        pr_assignee_dicts += add_key_value_pair_to_dicts(other_pr_data["assignees"], dict_key, pull_request_id)
        pr_reviewer_dicts += add_key_value_pair_to_dicts(other_pr_data["reviewers"], dict_key, pull_request_id)
        pr_metadata_dicts += add_key_value_pair_to_dicts(other_pr_data["metadata"], dict_key, pull_request_id)
        

    logger.info(f"{task_name}: Inserting other pr data of lengths: Labels: {len(pr_label_dicts)} - Assignees: {len(pr_assignee_dicts)} - Reviewers: {len(pr_reviewer_dicts)} - Metadata: {len(pr_metadata_dicts)}")

    # inserting pr labels
    # we are using pr_src_id and pull_request_id to determine if the label is already in the database.
    pr_label_natural_keys = ['pr_src_id', 'pull_request_id']
    pr_label_string_fields = ["pr_src_description"]
    db_session.insert_data(pr_label_dicts, PullRequestLabel, pr_label_natural_keys, string_fields=pr_label_string_fields)

    # inserting pr assignees
    # we are using pr_assignee_src_id and pull_request_id to determine if the label is already in the database.
    pr_assignee_natural_keys = ['pr_assignee_src_id', 'pull_request_id']
    db_session.insert_data(pr_assignee_dicts, PullRequestAssignee, pr_assignee_natural_keys)


    # inserting pr requested reviewers
    # we are using pr_src_id and pull_request_id to determine if the label is already in the database.
    pr_reviewer_natural_keys = ["pull_request_id", "pr_reviewer_src_id"]
    db_session.insert_data(pr_reviewer_dicts, PullRequestReviewer, pr_reviewer_natural_keys)
    
    # inserting pr metadata
    # we are using pull_request_id, pr_head_or_base, and pr_sha to determine if the label is already in the database.
    pr_metadata_natural_keys = ['pull_request_id', 'pr_head_or_base', 'pr_sha']
    pr_metadata_string_fields = ["pr_src_meta_label"]
    db_session.insert_data(pr_metadata_dicts, PullRequestMeta,
                        pr_metadata_natural_keys, string_fields=pr_metadata_string_fields)

    return True


def process_pull_request_review_contributor(pr_review: dict, tool_source: str, tool_version: str, data_source: str):

    # get contributor data and set pr cntrb_id
    user = pr_review["user"]
    if user is None:
        return None
    
    pr_review_cntrb = extract_needed_contributor_data(user, tool_source, tool_version, data_source)
    pr_review["cntrb_id"] = pr_review_cntrb["cntrb_id"]

    return pr_review_cntrb

@celery.task(base=SecondaryRepoCollectionTask)
def collect_pull_request_review_comments(repo_git: str, full_collection: bool) -> None:
    """
    Collect pull request review comments for a repository from the GitHub API.

    Fetches review comments and inserts them into the database along with
    their associated contributors. Uses batched processing to limit memory
    usage - processes comments in batches of ~1000 instead of accumulating all
    comments in memory before insertion.

    Args:
        repo_git: The repository's git URL (e.g., 'https://github.com/owner/repo').
        full_collection: If True, collects all review comments. If False, only
            collects comments created since the last secondary collection.

    Returns:
        None. Data is inserted directly into the database.

    Note:
        - Inherits error handling from SecondaryRepoCollectionTask base class.
        - Contributors are deduplicated within each batch before insertion.
        - Uses ON CONFLICT upsert logic to handle duplicate messages gracefully.
    """
    owner, repo = get_owner_repo(repo_git)

    review_msg_url = f"https://api.github.com/repos/{owner}/{repo}/pulls/comments"

    logger = logging.getLogger(collect_pull_request_review_comments.__name__)
    logger.debug(f"Collecting pull request review comments for {owner}/{repo}")

    repo_id = get_repo_by_repo_git(repo_git).repo_id

    if not full_collection:
        last_collected_date = get_secondary_data_last_collected(repo_id)

        if last_collected_date:
            # Subtract 2 days to ensure all data is collected
            core_data_last_collected = (last_collected_date - timedelta(days=2)).replace(tzinfo=timezone.utc)
            review_msg_url += f"?since={core_data_last_collected.isoformat()}"
        else:
            logger.warning(f"core_data_last_collected is NULL for recollection on repo: {repo_git}")

    pr_reviews = get_pull_request_reviews_by_repo_id(repo_id)

    # Build mapping once: github pr_review_src_id -> collectoss pr_review_id
    pr_review_id_mapping = {review.pr_review_src_id: review.pr_review_id for review in pr_reviews}

    if not pr_review_id_mapping:
        logger.debug(f"{owner}/{repo} No PR reviews to collect review comments for")
        return

    tool_source = "Pr review comment task"
    tool_version = "2.0"
    data_source = "Github API"

    key_auth = GithubRandomKeyAuth(logger)
    github_data_access = GithubDataAccess(key_auth, logger)

    pr_review_comment_batch_size = get_batch_size()

    # Batch processing: accumulate comments until batch size reached, then flush
    contributors = []
    pr_review_comment_dicts = []
    pr_review_msg_mapping_data = {}
    total_refs_inserted = 0

    # Single-pass extraction: get both contributor and comment data together
    for comment in github_data_access.paginate_resource(review_msg_url):
        # Extract contributor
        _, contributor = process_github_comment_contributors(comment, tool_source, tool_version, data_source)
        if contributor is not None:
            contributors.append(contributor)

        # Extract message data (only if it has a pr review id)
        if comment.get("pull_request_review_id"):
            pr_review_comment_dicts.append(
                extract_needed_message_data(comment, platform_id, repo_id, tool_source, tool_version, data_source)
            )
            # Map github message id to raw comment data for later ref creation
            pr_review_msg_mapping_data[comment["id"]] = comment

        # Flush batch when threshold reached (check both to prevent unbounded growth)
        if len(pr_review_comment_dicts) >= pr_review_comment_batch_size or len(contributors) >= pr_review_comment_batch_size:
            refs_inserted = _flush_pr_review_comment_batch(
                logger, contributors, pr_review_comment_dicts, pr_review_msg_mapping_data,
                pr_review_id_mapping, repo_id, tool_version, data_source, owner, repo
            )
            total_refs_inserted += refs_inserted
            contributors.clear()
            pr_review_comment_dicts.clear()
            pr_review_msg_mapping_data.clear()

    # Flush any remaining data
    if pr_review_comment_dicts:
        refs_inserted = _flush_pr_review_comment_batch(
            logger, contributors, pr_review_comment_dicts, pr_review_msg_mapping_data,
            pr_review_id_mapping, repo_id, tool_version, data_source, owner, repo
        )
        total_refs_inserted += refs_inserted

    if total_refs_inserted == 0:
        logger.debug(f"{owner}/{repo} No pr review comments found for repo")
    else:
        logger.info(f"{owner}/{repo}: Completed - collected {total_refs_inserted} pr review comment refs total")


def _flush_contributors(logger, contributors: list, owner: str, repo: str, context: str) -> None:
    """
    Deduplicate and insert contributors for a batch.

    Shared helper used by both PR review and PR review comment flush functions.
    Handles deduplication via remove_duplicate_dicts() and bulk insert via
    batch_insert_contributors().

    Args:
        logger: Logger instance for status messages.
        contributors: List of contributor dicts to insert.
        owner: Repository owner (for log messages).
        repo: Repository name (for log messages).
        context: Description of what's being processed (e.g., "PR reviews", "PR review comments").
    """
    if contributors:
        unique_contributors = remove_duplicate_dicts(contributors)
        logger.info(f"{owner}/{repo} {context}: Inserting {len(unique_contributors)} contributors")
        batch_insert_contributors(logger, unique_contributors)


def _flush_pr_review_batch(db_session, contributors: list, pr_reviews: list, logger, owner: str, repo: str) -> None:
    """
    Insert accumulated PR review batch data into the database.

    Handles contributor deduplication before insertion and bulk inserts both
    contributors and PR reviews. Uses ON CONFLICT upsert logic via insert_data().

    Args:
        db_session: DatabaseSession instance for database operations.
        contributors: List of contributor dicts to insert. Will be deduplicated
            using remove_duplicate_dicts() before insertion.
        pr_reviews: List of PR review dicts to insert.
        logger: Logger instance for status messages.
        owner: Repository owner (for log messages).
        repo: Repository name (for log messages).

    Returns:
        None. Lists are NOT cleared by this function - caller must clear them.
    """
    _flush_contributors(logger, contributors, owner, repo, "PR reviews")

    if pr_reviews:
        logger.info(f"{owner}/{repo}: Inserting {len(pr_reviews)} pr reviews")
        pr_review_natural_keys = ["pr_review_src_id"]
        pr_review_string_fields = ["pr_review_body"]
        db_session.insert_data(pr_reviews, PullRequestReview, pr_review_natural_keys, string_fields=pr_review_string_fields)


def _flush_pr_review_comment_batch(
    logger,
    contributors: list,
    pr_review_comment_dicts: list,
    pr_review_msg_mapping_data: dict,
    pr_review_id_mapping: dict,
    repo_id: int,
    tool_version: str,
    data_source: str,
    owner: str,
    repo: str
) -> int:
    """
    Insert accumulated PR review comment batch data into the database.

    Handles contributor deduplication before insertion, bulk inserts both
    contributors and messages, then creates the message-to-review reference links.
    Uses ON CONFLICT upsert logic via bulk_insert_dicts().

    Args:
        logger: Logger instance for status messages.
        contributors: List of contributor dicts to insert. Will be deduplicated
            using remove_duplicate_dicts() before insertion.
        pr_review_comment_dicts: List of message dicts to insert into Message table.
        pr_review_msg_mapping_data: Dict mapping github_msg_id to raw comment data
            (needed for creating review refs after message insert).
        pr_review_id_mapping: Dict mapping github pr_review_src_id to collectoss pr_review_id.
        repo_id: The repository ID.
        tool_version: Tool version string for metadata.
        data_source: Data source string for metadata.
        owner: Repository owner (for log messages).
        repo: Repository name (for log messages).

    Returns:
        Number of PR review message refs successfully inserted.
    """
    _flush_contributors(logger, contributors, owner, repo, "PR review comments")

    if not pr_review_comment_dicts:
        return 0

    logger.info(f"{owner}/{repo}: Inserting {len(pr_review_comment_dicts)} pr review comments")
    message_natural_keys = ["platform_msg_id", "pltfrm_id"]
    message_return_columns = ["msg_id", "platform_msg_id"]
    message_string_fields = ["msg_text"]
    message_return_data = bulk_insert_dicts(
        logger, pr_review_comment_dicts, Message, message_natural_keys,
        return_columns=message_return_columns, string_fields=message_string_fields
    )

    if message_return_data is None:
        return 0

    pr_review_message_ref_insert_data = []
    for data in message_return_data:
        msg_id = data["msg_id"]
        github_msg_id = data["platform_msg_id"]

        comment = pr_review_msg_mapping_data[github_msg_id]
        comment["msg_id"] = msg_id

        github_pr_review_id = comment["pull_request_review_id"]

        try:
            pr_review_id = pr_review_id_mapping[github_pr_review_id]
        except KeyError:
            logger.warning(f"{owner}/{repo}: Could not find related pr review. We were searching for pr review with id: {github_pr_review_id}")
            continue

        pr_review_message_ref = extract_pr_review_message_ref_data(
            comment, pr_review_id, github_pr_review_id, repo_id, tool_version, data_source
        )
        pr_review_message_ref_insert_data.append(pr_review_message_ref)

    if pr_review_message_ref_insert_data:
        logger.info(f"{owner}/{repo}: Inserting {len(pr_review_message_ref_insert_data)} pr review refs")
        pr_comment_ref_natural_keys = ["pr_review_msg_src_id"]
        pr_review_msg_ref_string_columns = ["pr_review_msg_diff_hunk"]
        bulk_insert_dicts(
            logger, pr_review_message_ref_insert_data, PullRequestReviewMessageRef,
            pr_comment_ref_natural_keys, string_fields=pr_review_msg_ref_string_columns
        )

    return len(pr_review_message_ref_insert_data)


@celery.task(base=SecondaryRepoCollectionTask)
def collect_pull_request_reviews(repo_git: str, full_collection: bool) -> None:
    """
    Collect pull request reviews for a repository from the GitHub API.

    Fetches reviews for each PR and inserts them into the database along with
    their associated contributors. Uses batched processing to limit memory
    usage - processes reviews in batches of ~1000 instead of accumulating all
    reviews in memory before insertion.

    Args:
        repo_git: The repository's git URL (e.g., 'https://github.com/owner/repo').
        full_collection: If True, collects reviews for all PRs. If False, only
            collects reviews for PRs updated since the last secondary collection.

    Returns:
        None. Data is inserted directly into the database.

    Note:
        - Inherits error handling from SecondaryRepoCollectionTask base class.
        - Contributors are deduplicated within each batch before insertion.
        - Uses ON CONFLICT upsert logic to handle duplicate reviews gracefully.
    """
    logger = logging.getLogger(collect_pull_request_reviews.__name__)

    owner, repo = get_owner_repo(repo_git)

    tool_version = "2.0"
    tool_source = "pull_request_reviews"
    data_source = "Github API"

    with GithubTaskManifest(logger) as manifest:

        db_session = manifest.db_session

        query = db_session.session.query(Repo).filter(Repo.repo_git == repo_git)
        repo_id = execute_session_query(query, 'one').repo_id

        if full_collection:
            query = db_session.session.query(PullRequest).filter(PullRequest.repo_id == repo_id).order_by(PullRequest.pr_src_number)
            prs = execute_session_query(query, 'all')
        else:
            last_collected = get_secondary_data_last_collected(repo_id).date()
            prs = get_updated_prs(repo_id, last_collected)

        pr_count = len(prs)
        if pr_count == 0:
            logger.debug(f"{owner}/{repo} No PRs to collect reviews for")
            return

        logger.info(f"{owner}/{repo}: Collecting reviews for {pr_count} PRs")

        github_data_access = GithubDataAccess(manifest.key_auth, logger)

        pr_review_batch_size = get_batch_size()

        # Batch processing: accumulate reviews until batch size reached, then flush
        contributors = []
        pr_review_dicts = []
        total_reviews_collected = 0

        for index, pr in enumerate(prs):
            pr_number = pr.pr_src_number
            pull_request_id = pr.pull_request_id

            # Log progress every 100 PRs
            if index % 100 == 0:
                logger.debug(f"{owner}/{repo} Processing PR {index + 1} of {pr_count}")

            pr_review_url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}/reviews"

            try:
                pr_reviews = list(github_data_access.paginate_resource(pr_review_url))
            except UrlNotFoundException as e:
                logger.warning(f"{owner}/{repo} PR #{pr_number}: {e}")
                continue

            # Single-pass extraction: get both contributor and review data together
            for review in pr_reviews:
                # Extract contributor
                contributor = process_pull_request_review_contributor(review, tool_source, tool_version, data_source)
                if contributor:
                    contributors.append(contributor)

                # Extract review data (only if contributor was successfully linked)
                if "cntrb_id" in review:
                    pr_review_dicts.append(
                        extract_needed_pr_review_data(review, pull_request_id, repo_id, platform_id, tool_version, data_source)
                    )

            # Flush batch when threshold reached
            if len(pr_review_dicts) >= pr_review_batch_size:
                _flush_pr_review_batch(db_session, contributors, pr_review_dicts, logger, owner, repo)
                total_reviews_collected += len(pr_review_dicts)
                contributors.clear()
                pr_review_dicts.clear()

        # Flush any remaining data
        if pr_review_dicts:
            _flush_pr_review_batch(db_session, contributors, pr_review_dicts, logger, owner, repo)
            total_reviews_collected += len(pr_review_dicts)

        if total_reviews_collected == 0:
            logger.debug(f"{owner}/{repo} No pr reviews found for repo")
        else:
            logger.info(f"{owner}/{repo}: Completed - collected {total_reviews_collected} reviews total")
