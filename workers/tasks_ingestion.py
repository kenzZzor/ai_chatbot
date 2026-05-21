from __future__ import annotations

from ingest.sync import sync_website_to_database
from workers.celery_app import celery_app


@celery_app.task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def sync_website_task(self, url: str, max_pages: int = 20) -> dict[str, int]:
    stats = sync_website_to_database(start_url=url, max_pages=max_pages)
    return stats.__dict__

