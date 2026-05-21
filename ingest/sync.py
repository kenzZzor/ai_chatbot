from __future__ import annotations

import argparse
import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai.embeddings import embed_texts, get_embedding_model
from ai.retrieval import split_into_chunks
from db.models import Chunk, CrawlRun, Document, DocumentVersion, Embedding, Source
from db.session import session_scope
from ingest.website import PageContent, crawl_website


EXTRACTION_VERSION = "website-html-v2"
EMBEDDING_PROVIDER = "gemini"


@dataclass(frozen=True)
class SyncStats:
    discovered: int
    created_documents: int
    changed_documents: int
    unchanged_documents: int
    deleted_documents: int
    created_chunks: int
    created_embeddings: int


def sync_website_to_database(start_url: str, max_pages: int = 20) -> SyncStats:
    pages = crawl_website(start_url=start_url, max_pages=max_pages)
    if not pages:
        raise RuntimeError("No supported pages/files were extracted. Knowledge base was not updated.")

    return sync_pages_to_database(start_url=start_url, pages=pages, source_type="website")


def sync_pages_to_database(
    *,
    start_url: str,
    pages: list[PageContent],
    source_type: str = "website",
    source_name: str | None = None,
    mark_missing_deleted: bool = True,
) -> SyncStats:
    if not pages:
        raise RuntimeError("No pages were extracted. Knowledge base was not updated.")

    with session_scope() as session:
        source = _get_or_create_source(
            session,
            start_url,
            source_name=source_name,
            source_type=source_type,
        )
        crawl_run = CrawlRun(source_id=source.id, status="running", stats={})
        session.add(crawl_run)
        session.flush()

        try:
            stats = _store_pages(
                session,
                source,
                crawl_run,
                pages,
                mark_missing_deleted=mark_missing_deleted,
            )
            crawl_run.status = "completed"
            crawl_run.finished_at = datetime.now(timezone.utc)
            crawl_run.stats = stats.__dict__
            return stats
        except Exception as exc:
            crawl_run.status = "failed"
            crawl_run.finished_at = datetime.now(timezone.utc)
            crawl_run.error = str(exc)
            raise


def _store_pages(
    session: Session,
    source: Source,
    crawl_run: CrawlRun,
    pages: list[PageContent],
    mark_missing_deleted: bool = True,
) -> SyncStats:
    seen_urls: set[str] = set()
    created_documents = 0
    changed_documents = 0
    unchanged_documents = 0
    deleted_documents = 0
    created_chunks = 0
    created_embeddings = 0

    for page in pages:
        canonical_url = page.canonical_url or page.url
        seen_urls.add(canonical_url)
        document = session.scalar(
            select(Document).where(
                Document.source_id == source.id,
                Document.canonical_url == canonical_url,
            )
        )
        if document is None:
            document = Document(
                source_id=source.id,
                canonical_url=canonical_url,
                title=page.title,
                content_type=page.content_type,
                language="ru",
                status="active",
                metadata_=page.metadata or {},
                last_seen_at=datetime.now(timezone.utc),
            )
            session.add(document)
            session.flush()
            created_documents += 1
        else:
            document.title = page.title or document.title
            document.content_type = page.content_type
            document.metadata_ = _merge_metadata(document.metadata_, page.metadata or {})
            document.status = "active"
            document.last_seen_at = datetime.now(timezone.utc)

        raw_hash = page.raw_hash or _sha256(page.text)
        normalized_text = _normalize_for_hashing(page.text)
        normalized_hash = _sha256(f"{EXTRACTION_VERSION}\n{normalized_text}")
        existing_version = session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id,
                DocumentVersion.normalized_hash == normalized_hash,
                DocumentVersion.extraction_version == EXTRACTION_VERSION,
            )
        )
        if existing_version is not None:
            unchanged_documents += 1
            continue

        version = DocumentVersion(
            document_id=document.id,
            crawl_run_id=crawl_run.id,
            raw_hash=raw_hash,
            normalized_hash=normalized_hash,
            raw_content=None,
            normalized_text=normalized_text,
            extraction_version=EXTRACTION_VERSION,
        )
        session.add(version)
        session.flush()
        changed_documents += 1

        enriched_text = _build_retrieval_text(page=page, canonical_url=canonical_url, normalized_text=normalized_text)
        chunks = split_into_chunks(enriched_text)
        vectors = embed_texts(chunks)
        if len(vectors) != len(chunks):
            raise RuntimeError(f"Embedding count mismatch: got {len(vectors)} for {len(chunks)} chunks.")

        for index, (chunk_text, vector) in enumerate(zip(chunks, vectors, strict=True)):
            chunk = Chunk(
                document_version_id=version.id,
                document_id=document.id,
                chunk_index=index,
                text=chunk_text,
                text_hash=_sha256(chunk_text),
                token_count=None,
                char_count=len(chunk_text),
                metadata_={
                    "source_url": page.url,
                    "canonical_url": canonical_url,
                    "title": page.title,
                    "content_type": page.content_type,
                    "headings": (page.metadata or {}).get("headings", []),
                },
            )
            session.add(chunk)
            session.flush()
            created_chunks += 1

            session.add(
                Embedding(
                    chunk_id=chunk.id,
                    provider=EMBEDDING_PROVIDER,
                    model=get_embedding_model(),
                    dimension=len(vector),
                    embedding=vector,
                )
            )
            created_embeddings += 1

    if mark_missing_deleted and seen_urls:
        active_documents = session.scalars(
            select(Document).where(
                Document.source_id == source.id,
                Document.status == "active",
            )
        ).all()
        for document in active_documents:
            if document.canonical_url not in seen_urls:
                document.status = "deleted"
                deleted_documents += 1

    return SyncStats(
        discovered=len(pages),
        created_documents=created_documents,
        changed_documents=changed_documents,
        unchanged_documents=unchanged_documents,
        deleted_documents=deleted_documents,
        created_chunks=created_chunks,
        created_embeddings=created_embeddings,
    )


def _merge_metadata(existing: dict[str, object] | None, new: dict[str, object]) -> dict[str, object]:
    merged = dict(existing or {})
    merged.update(new)
    return merged


def _build_retrieval_text(page: PageContent, canonical_url: str, normalized_text: str) -> str:
    metadata = page.metadata or {}
    description = metadata.get("description") or metadata.get("og_description")
    headings = metadata.get("headings") or []
    heading_text = "\n".join(str(item) for item in headings[:10]) if isinstance(headings, list) else ""
    parts = [
        f"Источник: {canonical_url}",
        f"Раздел: {page.title}" if page.title else "",
        f"Описание: {description}" if description else "",
        f"Заголовки страницы:\n{heading_text}" if heading_text else "",
        normalized_text,
    ]
    return "\n\n".join(part for part in parts if part).strip()


def _get_or_create_source(
    session: Session,
    start_url: str,
    source_name: str | None = None,
    source_type: str = "website",
) -> Source:
    parsed = urlparse(start_url if "://" in start_url else f"https://{start_url}")
    base_url = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else start_url
    name = source_name or parsed.netloc or start_url

    source = session.scalar(select(Source).where(Source.type == source_type, Source.base_url == base_url))
    if source is not None:
        return source

    source = Source(type=source_type, name=name, base_url=base_url, config={})
    session.add(source)
    session.flush()
    return source


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalize_for_hashing(text: str) -> str:
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync website content into PostgreSQL knowledge base.")
    parser.add_argument("url", help="Website URL.")
    parser.add_argument("--max-pages", type=int, default=20, help="Maximum number of pages to crawl.")
    args = parser.parse_args()

    stats = sync_website_to_database(start_url=args.url, max_pages=args.max_pages)
    print(stats)


if __name__ == "__main__":
    main()
