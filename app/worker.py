from __future__ import annotations

import logging
import threading

from .config import get_settings
from .runtime import create_job_runtime
from .task_queue import celery_app
from .repository import utcnow


logger = logging.getLogger(__name__)


@celery_app.task(name="querylens.execute_job", acks_late=True, reject_on_worker_lost=True)
def execute_job(job_id: str) -> bool:
    runner, repo = create_job_runtime()
    settings = get_settings()
    try:
        if not repo.claim_job(job_id, settings.job_lease_seconds):
            return False

        stop_heartbeat = threading.Event()

        def heartbeat() -> None:
            interval = max(5, settings.job_lease_seconds // 3)
            while not stop_heartbeat.wait(interval):
                try:
                    repo.heartbeat_job(job_id, settings.job_lease_seconds)
                except Exception:
                    logger.exception("Could not renew job lease. job_id=%s", job_id)

        thread = threading.Thread(target=heartbeat, name=f"job-heartbeat-{job_id}", daemon=True)
        thread.start()
        try:
            runner.execute_job(job_id)
        except Exception as exc:
            logger.exception("Unhandled job execution failure. job_id=%s", job_id)
            repo.update_job(
                job_id,
                status="failed",
                progress=100,
                error=f"Job execution failed. {exc.__class__.__name__}: {exc}",
                completed_at=utcnow(),
                lease_expires_at=None,
            )
            raise
        finally:
            stop_heartbeat.set()
            thread.join(timeout=2)
        return True
    finally:
        repo.engine.dispose()


@celery_app.task(name="querylens.enqueue_database_refresh")
def enqueue_database_refresh() -> str:
    runner, repo = create_job_runtime()
    try:
        return runner.enqueue(
            "database_refresh",
            owner_id="local-user",
            workspace_id="local-workspace",
            dataset_id=None,
        )
    finally:
        repo.engine.dispose()
