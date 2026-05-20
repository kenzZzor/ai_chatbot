from __future__ import annotations

import os

from google.genai import types

from ai.embeddings import get_gemini_client, with_gemini_retries
from ai.retrieval import SearchResult, retrieve


DEFAULT_MODEL = "gemini-2.5-flash"


def answer_question(question: str) -> tuple[str, list[SearchResult]]:
    results = retrieve(question)
    if not results:
        return (
            "В базе знаний компании нет информации, чтобы ответить на этот вопрос.",
            [],
        )

    context = "\n\n".join(f"Фрагмент {index + 1}:\n{item.text}" for index, item in enumerate(results))
    answer = ask_model(context=context, question=question)
    return answer, results


def ask_model(context: str, question: str) -> str:
    client = get_gemini_client()
    response = with_gemini_retries(
        lambda: client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", DEFAULT_MODEL),
            contents=(
                "Контекст компании:\n"
                f"{context}\n\n"
                "Вопрос пользователя:\n"
                f"{question}"
            ),
            config=types.GenerateContentConfig(
                system_instruction=(
                    "Ты помощник компании. Отвечай только по предоставленному контексту. "
                    "Если в контексте нет ответа, прямо скажи, что в базе знаний компании нет такой информации. "
                    "Не добавляй сведения из интернета или общих знаний."
                ),
                temperature=0.2,
            ),
        ),
    )
    return (response.text or "").strip()
