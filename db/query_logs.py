from __future__ import annotations

import os
import time

from db.models import QueryLog
from db.session import is_database_configured, session_scope


def log_query(
    *,
    question: str,
    answer: str,
    retrieved_results: list[object],
    started_at: float,
) -> None:
    if not is_database_configured():
        return

    try:
        chunk_ids = [getattr(result, "chunk_id") for result in retrieved_results if getattr(result, "chunk_id", None)]
        scores = {
            "items": [
                {
                    "chunk_id": getattr(result, "chunk_id", None),
                    "score": getattr(result, "score", None),
                    "source_url": getattr(result, "source_url", None),
                }
                for result in retrieved_results
            ]
        }
        with session_scope() as session:
            session.add(
                QueryLog(
                    question=question,
                    answer=answer,
                    model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
                    embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
                    latency_ms=int((time.monotonic() - started_at) * 1000),
                    retrieved_chunk_ids=chunk_ids or None,
                    scores=scores,
                    safety_flags={},
                )
            )
    except Exception as exc:
        print(f"Query log skipped: {exc}")

