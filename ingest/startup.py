from __future__ import annotations

import os

import config  # noqa: F401
from ingest.sync import sync_website_to_database


def refresh_knowledge_base_from_env() -> int | None:
    if os.getenv("COMPANY_SYNC_ON_STARTUP", "false").lower() not in {"1", "true", "yes"}:
        return None

    website_url = os.getenv("COMPANY_WEBSITE_URL", "").strip()
    if not website_url:
        return None

    max_pages = int(os.getenv("COMPANY_KB_MAX_PAGES", "20"))
    stats = sync_website_to_database(start_url=website_url, max_pages=max_pages)
    return stats.discovered
