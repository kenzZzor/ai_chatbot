from __future__ import annotations

from dataclasses import dataclass
import re

from sqlalchemy import text

from ai.embeddings import embed_query, get_embedding_model
from ai.retrieval import SearchResult
from db.session import is_database_configured, session_scope


@dataclass(frozen=True)
class DatabaseSearchResult(SearchResult):
    chunk_id: int
    source_url: str | None
    title: str | None


def retrieve_from_database(question: str, top_k: int = 3, min_score: float = 0.2) -> list[DatabaseSearchResult]:
    if not is_database_configured():
        return []

    try:
        query_vector = embed_query(question)
    except Exception as exc:
        print(f"Gemini embeddings unavailable, using database text search fallback: {exc}")
        return retrieve_from_database_text_search(question=question, top_k=top_k)

    vector_literal = _to_vector_literal(query_vector)

    sql = text(
        """
        WITH latest_versions AS (
            SELECT DISTINCT ON (document_id) id, document_id
            FROM document_versions
            ORDER BY document_id, created_at DESC, id DESC
        ),
        vector_candidates AS (
            SELECT
                c.id,
                c.text,
                d.canonical_url AS source_url,
                d.title,
                1 - (e.embedding <=> CAST(:query_vector AS vector)) AS vector_score
            FROM embeddings e
            JOIN chunks c ON c.id = e.chunk_id
            JOIN documents d ON d.id = c.document_id
            JOIN latest_versions lv ON lv.id = c.document_version_id
            WHERE d.status = 'active'
              AND e.provider = 'gemini'
              AND e.model = :embedding_model
            ORDER BY e.embedding <=> CAST(:query_vector AS vector)
            LIMIT :candidate_limit
        ),
        fts_candidates AS (
            SELECT
                c.id,
                c.text,
                d.canonical_url AS source_url,
                d.title,
                ts_rank_cd(c.search_vector, plainto_tsquery('russian', :question)) AS fts_score
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            JOIN latest_versions lv ON lv.id = c.document_version_id
            WHERE d.status = 'active'
              AND c.search_vector @@ plainto_tsquery('russian', :question)
            ORDER BY fts_score DESC
            LIMIT :candidate_limit
        ),
        candidates AS (
            SELECT
                COALESCE(vc.id, fc.id) AS id,
                COALESCE(vc.text, fc.text) AS text,
                COALESCE(vc.source_url, fc.source_url) AS source_url,
                COALESCE(vc.title, fc.title) AS title,
                COALESCE(vc.vector_score, 0) AS vector_score,
                COALESCE(fc.fts_score, 0) AS fts_score
            FROM vector_candidates vc
            FULL OUTER JOIN fts_candidates fc ON fc.id = vc.id
        )
        SELECT
            id,
            text,
            source_url,
            title,
            (vector_score * 0.70 + fts_score * 0.30) AS score
        FROM candidates
        WHERE vector_score >= :min_score OR fts_score > 0
        ORDER BY score DESC
        LIMIT :top_k
        """
    )

    try:
        with session_scope() as session:
            rows = session.execute(
                sql,
                {
                    "query_vector": vector_literal,
                    "embedding_model": get_embedding_model(),
                    "question": question,
                    "candidate_limit": max(top_k * 10, 30),
                    "min_score": min_score,
                    "top_k": top_k,
                },
            ).mappings()
            return [
                DatabaseSearchResult(
                    chunk_id=row["id"],
                    text=row["text"],
                    score=float(row["score"]),
                    source_url=row["source_url"],
                    title=row["title"],
                )
                for row in rows
            ]
    except Exception as exc:
        print(f"Database vector search failed, using database text search fallback: {exc}")
        return retrieve_from_database_text_search(question=question, top_k=top_k)


def retrieve_from_database_text_search(question: str, top_k: int = 3) -> list[DatabaseSearchResult]:
    if not is_database_configured():
        return []

    terms = _extract_search_terms(question)
    like_conditions = []
    params: dict[str, object] = {
        "question": question,
        "top_k": top_k,
    }
    for index, term in enumerate(terms[:8]):
        key = f"term_{index}"
        like_conditions.append(f"lower(c.text) LIKE :{key}")
        params[key] = f"%{term}%"

    like_sql = " OR ".join(like_conditions) if like_conditions else "false"
    like_score_sql = " + ".join(
        f"CASE WHEN lower(c.text) LIKE :term_{index} THEN 0.15 ELSE 0 END"
        for index in range(min(len(terms), 8))
    ) or "0"

    sql = text(
        f"""
        WITH latest_versions AS (
            SELECT DISTINCT ON (document_id) id, document_id
            FROM document_versions
            ORDER BY document_id, created_at DESC, id DESC
        ),
        query AS (
            SELECT websearch_to_tsquery('russian', :question) AS value
        )
        SELECT
            c.id,
            c.text,
            d.canonical_url AS source_url,
            d.title,
            ts_rank_cd(c.search_vector, query.value) + {like_score_sql} AS score
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        JOIN latest_versions lv ON lv.id = c.document_version_id
        CROSS JOIN query
        WHERE d.status = 'active'
          AND (
            c.search_vector @@ query.value
            OR {like_sql}
          )
        ORDER BY score DESC
        LIMIT :top_k
        """
    )

    with session_scope() as session:
        rows = session.execute(sql, params).mappings()
        return [
            DatabaseSearchResult(
                chunk_id=row["id"],
                text=row["text"],
                score=float(row["score"]),
                source_url=row["source_url"],
                title=row["title"],
            )
            for row in rows
        ]


def _to_vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"


def _extract_search_terms(question: str) -> list[str]:
    stop_words = {
        "сколько",
        "стоит",
        "стоят",
        "цена",
        "цены",
        "цену",
        "они",
        "она",
        "это",
        "есть",
        "для",
        "про",
    }
    terms = []
    for token in re.findall(r"[0-9a-zа-яё]+", question.lower()):
        if len(token) < 3 or token in stop_words:
            continue
        terms.append(token)
    return terms
