from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ai.llm import answer_question
from ingest.startup import refresh_knowledge_base_from_env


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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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
