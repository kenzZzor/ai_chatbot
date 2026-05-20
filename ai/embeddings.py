from __future__ import annotations

import os
import time
from typing import Callable, Iterable, TypeVar

from google import genai
from google.genai import errors
from google.genai import types

import config  # noqa: F401

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
MAX_EMBEDDING_BATCH_SIZE = 100
_RETRYABLE_STATUS_CODES = {408, 409, 429}
_gemini_client_cache: genai.Client | None = None
T = TypeVar("T")


def get_gemini_client() -> genai.Client:
    global _gemini_client_cache

    if _gemini_client_cache is not None:
        return _gemini_client_cache

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY environment variable or add it to .env.")
    _gemini_client_cache = genai.Client(api_key=api_key)
    return _gemini_client_cache


def get_embedding_model() -> str:
    return os.getenv("GEMINI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)


def embed_texts(texts: Iterable[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    items = [text.strip() for text in texts if text.strip()]
    if not items:
        return []

    client = get_gemini_client()
    vectors: list[list[float]] = []

    for batch in _batched(items, MAX_EMBEDDING_BATCH_SIZE):
        response = with_gemini_retries(
            lambda: client.models.embed_content(
                model=get_embedding_model(),
                contents=batch,
                config=types.EmbedContentConfig(task_type=task_type),
            )
        )
        vectors.extend(embedding.values for embedding in response.embeddings or [])

    return vectors


def embed_query(question: str) -> list[float]:
    vectors = embed_texts([question], task_type="RETRIEVAL_QUERY")
    if not vectors:
        raise ValueError("Question is empty.")
    return vectors[0]


def _batched(items: list[str], size: int) -> list[list[str]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def with_gemini_retries(operation: Callable[[], T]) -> T:
    max_attempts = max(1, int(os.getenv("GEMINI_API_MAX_ATTEMPTS", "4")))
    base_delay = max(0.0, float(os.getenv("GEMINI_API_RETRY_BASE_SECONDS", "1.0")))

    for attempt in range(max_attempts):
        try:
            return operation()
        except errors.APIError as exc:
            if attempt == max_attempts - 1 or not _is_retryable_gemini_error(exc):
                raise

            delay = base_delay * (2**attempt)
            print(
                f"Gemini API temporary error ({exc.code} {exc.status}); "
                f"retrying in {delay:.1f}s..."
            )
            time.sleep(delay)

    raise RuntimeError("Gemini API retry loop exited unexpectedly.")


def _is_retryable_gemini_error(exc: errors.APIError) -> bool:
    code = exc.code
    return code in _RETRYABLE_STATUS_CODES or 500 <= code < 600
