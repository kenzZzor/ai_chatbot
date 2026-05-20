from __future__ import annotations

import os

import config  # noqa: F401
from ingest.website import DEFAULT_OUTPUT_FILE
from ingest.website import ingest_website


def refresh_knowledge_base_from_env() -> int | None:
    website_url = os.getenv("COMPANY_WEBSITE_URL", "").strip()
    if not website_url:
        return None

    max_pages = int(os.getenv("COMPANY_KB_MAX_PAGES", "20"))
    try:
        pages = ingest_website(start_url=website_url, max_pages=max_pages)
    except RuntimeError as exc:
        if DEFAULT_OUTPUT_FILE.exists() and DEFAULT_OUTPUT_FILE.stat().st_size > 0:
            print(f"Knowledge base refresh skipped: {exc}")
            print(f"Using existing knowledge base: {DEFAULT_OUTPUT_FILE}")
            return None
        raise

    return len(pages)
