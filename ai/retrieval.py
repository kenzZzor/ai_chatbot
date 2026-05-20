from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai.embeddings import embed_query, embed_texts, get_embedding_model


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = BASE_DIR / "data" / "company_info.txt"
INDEX_FILE = BASE_DIR / "data" / "vector_store.json"
SPLITTER_VERSION = 2
_index_cache: dict[str, Any] | None = None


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
    global _index_cache

    source_text = DATA_FILE.read_text(encoding="utf-8")
    source_hash = _sha256(source_text)

    if not force and INDEX_FILE.exists():
        existing = _read_index()
        if (
            existing.get("source_hash") == source_hash
            and existing.get("embedding_provider") == "gemini"
            and existing.get("embedding_model") == get_embedding_model()
            and existing.get("splitter_version") == SPLITTER_VERSION
        ):
            _index_cache = existing
            return

    chunks = split_into_chunks(source_text)
    embeddings = embed_texts(chunks)
    if len(embeddings) != len(chunks):
        raise RuntimeError(
            f"Embedding count mismatch: got {len(embeddings)} vectors for {len(chunks)} chunks."
        )

    index = {
        "source_file": str(DATA_FILE.relative_to(BASE_DIR)),
        "source_hash": source_hash,
        "embedding_provider": "gemini",
        "embedding_model": get_embedding_model(),
        "splitter_version": SPLITTER_VERSION,
        "chunks": [
            {"text": chunk, "embedding": embedding}
            for chunk, embedding in zip(chunks, embeddings, strict=True)
        ],
    }

    INDEX_FILE.write_text(
        json.dumps(index, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _index_cache = index


def retrieve(question: str, top_k: int = 3, min_score: float = 0.2) -> list[SearchResult]:
    index = _get_cached_index()
    query_vector = embed_query(question)

    results = [
        SearchResult(
            text=item["text"],
            score=_cosine_similarity(query_vector, item["embedding"]),
        )
        for item in index["chunks"]
    ]
    results.sort(key=lambda item: item.score, reverse=True)
    return [item for item in results[:top_k] if item.score >= min_score]


def _read_index() -> dict[str, Any]:
    return json.loads(INDEX_FILE.read_text(encoding="utf-8"))


def _get_cached_index() -> dict[str, Any]:
    global _index_cache

    if _index_cache is None:
        build_index()
    if _index_cache is None:
        _index_cache = _read_index()
    return _index_cache


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)
