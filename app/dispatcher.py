from __future__ import annotations

import logging
import time

from .config import get_settings
from .repository import Repository
from .task_queue import celery_app


logger = logging.getLogger(__name__)
TASK_NAME = "querylens.execute_job"


def dispatch_once(repo: Repository) -> bool:
    outbox = repo.claim_outbox()
    if not outbox:
        return False
    job_id = outbox["job_id"]
    try:
        celery_app.send_task(TASK_NAME, args=[job_id], task_id=job_id, queue="querylens.jobs")
        repo.mark_outbox_published(job_id)
    except Exception:
        repo.release_outbox(job_id)
        logger.exception("Could not dispatch job to Redis. job_id=%s", job_id)
    return True


def main() -> None:
    settings = get_settings()
    repo = Repository(settings.database_url or settings.sqlite_path)
    repo.init_db()
    try:
        while True:
            try:
                repo.recover_expired_jobs()
                if not dispatch_once(repo):
                    time.sleep(settings.dispatcher_poll_seconds)
            except Exception:
                logger.exception("Outbox dispatcher iteration failed.")
                time.sleep(settings.dispatcher_poll_seconds)
    finally:
        repo.engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
