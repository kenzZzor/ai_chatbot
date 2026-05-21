from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


SPLITTER_VERSION = 2
BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class SearchResult:
    text: str
    score: float


def split_into_chunks(text: str, max_chars: int | None = None, overlap: int = 250) -> list[str]:
    max_chars = max_chars or int(os.getenv("COMPANY_CHUNK_MAX_CHARS", "3000"))
    max_chunks = int(os.getenv("COMPANY_KB_MAX_CHUNKS", "90"))
    paragraphs = [_normalize_text_block(part) for part in text.split("\n\n") if part.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if not paragraph:
            continue

        if len(paragraph) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_split_long_text(paragraph, max_chars=max_chars, overlap=overlap))
            continue

        candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            current = paragraph

    if current:
        chunks.append(current)

    return chunks[:max_chunks]


def build_index(force: bool = False) -> None:
    raise RuntimeError(
        "File-based vector index was removed. Run database migrations and ingest data into PostgreSQL."
    )


def retrieve(question: str, top_k: int = 3, min_score: float = 0.2) -> list[SearchResult]:
    database_error: Exception | None = None

    try:
        from ai.db_retrieval import retrieve_from_database
        from db.session import is_database_configured

        if is_database_configured():
            return retrieve_from_database(question=question, top_k=top_k, min_score=min_score)
    except Exception as exc:
        database_error = exc
        print(f"Database retrieval failed, trying local text knowledge base fallback: {exc}")

    file_results = retrieve_from_text_file(question=question, top_k=top_k)
    if file_results:
        return file_results

    if database_error is not None:
        raise RuntimeError(f"Database retrieval failed: {database_error}") from database_error

    print("Knowledge base is not configured: DATABASE_URL is empty and local text file was not found.")
    return []


def retrieve_from_text_file(question: str, top_k: int = 3) -> list[SearchResult]:
    path = Path(os.getenv("COMPANY_INFO_FILE", "data/company_info.txt"))
    if not path.is_absolute():
        path = BASE_DIR / path
    if not path.exists() or not path.is_file():
        return []

    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []

    query_terms = _tokenize_for_text_search(question)
    if not query_terms:
        return []

    scored: list[SearchResult] = []
    for chunk in split_into_chunks(text):
        chunk_terms = set(_tokenize_for_text_search(chunk))
        if not chunk_terms:
            continue

        matched_terms = set(query_terms) & chunk_terms
        if not matched_terms:
            continue

        score = len(matched_terms) / max(len(set(query_terms)), 1)
        scored.append(SearchResult(text=chunk, score=score))

    scored.sort(key=lambda item: item.score, reverse=True)
    return scored[:top_k]


def _tokenize_for_text_search(text: str) -> list[str]:
    return [token for token in re.findall(r"[0-9a-zа-яё]+", text.lower()) if len(token) >= 3]


def _normalize_text_block(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _split_long_text(text: str, max_chars: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    start = 0

    while start < len(text):
        end = min(start + max_chars, len(text))
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        start = max(end - overlap, start + 1)

    return chunks
