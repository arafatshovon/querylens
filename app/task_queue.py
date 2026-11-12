from __future__ import annotations

from celery import Celery

from .config import get_settings


settings = get_settings()
celery_app = Celery("querylens", broker=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    imports=("app.worker",),
    task_routes={"querylens.execute_job": {"queue": "querylens.jobs"}},
)
