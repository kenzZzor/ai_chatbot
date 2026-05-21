from __future__ import annotations

import os

import config  # noqa: F401
from celery import Celery


broker_url = os.getenv("CELERY_BROKER_URL", os.getenv("REDIS_URL", "redis://localhost:6379/0"))
result_backend = os.getenv("CELERY_RESULT_BACKEND", broker_url)

celery_app = Celery(
    "company_rag",
    broker=broker_url,
    backend=result_backend,
    include=["workers.tasks_ingestion"],
)

celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_retry_delay=30,
)

