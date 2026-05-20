from __future__ import annotations

import os
from typing import Iterable

from google import genai
from google.genai import types

import config  # noqa: F401

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
MAX_EMBEDDING_BATCH_SIZE = 100


def get_gemini_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY environment variable or add it to .env.")
    return genai.Client(api_key=api_key)


def get_embedding_model() -> str:
    return os.getenv("GEMINI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)


def embed_texts(texts: Iterable[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    items = [text.strip() for text in texts if text.strip()]
    if not items:
        return []

    client = get_gemini_client()
    vectors: list[list[float]] = []

    for batch in _batched(items, MAX_EMBEDDING_BATCH_SIZE):
        response = client.models.embed_content(
            model=get_embedding_model(),
            contents=batch,
            config=types.EmbedContentConfig(task_type=task_type),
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
