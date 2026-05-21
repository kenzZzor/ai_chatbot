from __future__ import annotations

from contextlib import asynccontextmanager
import os

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from ai.llm import answer_question
from ingest.startup import refresh_knowledge_base_from_env
from ingest.sync import sync_website_to_database


@asynccontextmanager
async def lifespan(app: FastAPI):
    refreshed_pages = refresh_knowledge_base_from_env()
    if refreshed_pages is not None:
        print(f"Knowledge base refreshed from website. Pages: {refreshed_pages}")
    yield


app = FastAPI(title="Company RAG Chatbot", lifespan=lifespan)


class AskRequest(BaseModel):
    question: str = Field(min_length=1)


class Source(BaseModel):
    text: str
    score: float


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]


class SyncRequest(BaseModel):
    url: str | None = None
    max_pages: int = Field(default=20, ge=1, le=500)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    try:
        from sqlalchemy import text

        from db.session import is_database_configured, session_scope

        if is_database_configured():
            with session_scope() as session:
                session.execute(text("SELECT 1"))
            return {"status": "ready", "database": "ok"}
        return {"status": "ready", "database": "not_configured"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is not ready.") from exc


@app.post("/ask", response_model=AskResponse)
def ask(request: AskRequest) -> AskResponse:
    try:
        answer, results = answer_question(request.question)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return AskResponse(
        answer=answer,
        sources=[Source(text=item.text, score=round(item.score, 4)) for item in results],
    )


@app.post("/admin/sync")
def sync_knowledge_base(
    request: SyncRequest,
    background_tasks: BackgroundTasks,
    x_admin_api_key: str | None = Header(default=None),
) -> dict[str, str]:
    admin_api_key = os.getenv("ADMIN_API_KEY", "").strip()
    if not admin_api_key or x_admin_api_key != admin_api_key:
        raise HTTPException(status_code=401, detail="Unauthorized.")

    url = request.url or os.getenv("COMPANY_WEBSITE_URL", "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Set request.url or COMPANY_WEBSITE_URL.")

    background_tasks.add_task(sync_website_to_database, url, request.max_pages)
    return {"status": "scheduled"}
