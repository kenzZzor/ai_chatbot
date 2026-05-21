from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import config  # noqa: F401
from ingest.sync import sync_website_to_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one website sync into PostgreSQL.")
    parser.add_argument("--url", default=os.getenv("COMPANY_WEBSITE_URL", ""))
    parser.add_argument("--max-pages", type=int, default=int(os.getenv("COMPANY_KB_MAX_PAGES", "20")))
    args = parser.parse_args()

    if not args.url:
        raise RuntimeError("Pass --url or set COMPANY_WEBSITE_URL.")

    stats = sync_website_to_database(start_url=args.url, max_pages=args.max_pages)
    print(stats)


if __name__ == "__main__":
    main()
