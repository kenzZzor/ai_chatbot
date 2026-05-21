from __future__ import annotations

import os
import time

from google.genai import errors
from google.genai import types

from ai.embeddings import get_gemini_client, with_gemini_retries
from ai.paint_calculator import maybe_calculate_paint
from ai.retrieval import SearchResult, retrieve


DEFAULT_MODEL = "gemini-2.5-flash"


def answer_question(question: str) -> tuple[str, list[SearchResult]]:
    started_at = time.monotonic()
    paint_calculation = maybe_calculate_paint(question)
    if paint_calculation is not None:
        _log_query_if_available(
            question=question,
            answer=paint_calculation.answer,
            results=[],
            started_at=started_at,
        )
        return paint_calculation.answer, []

    results = retrieve(question)
    if not results:
        answer = "В базе знаний компании нет информации, чтобы ответить на этот вопрос."
        _log_query_if_available(question=question, answer=answer, results=[], started_at=started_at)
        return (answer, [])

    context = "\n\n".join(f"Фрагмент {index + 1}:\n{item.text}" for index, item in enumerate(results))
    try:
        answer = ask_model(context=context, question=question)
        if not answer:
            answer = _build_context_fallback_answer(results)
    except errors.APIError as exc:
        if exc.code == 429 or 500 <= exc.code < 600:
            print(f"Gemini generation unavailable, using retrieved context fallback: {exc}")
            answer = _build_context_fallback_answer(results)
        else:
            raise
    except Exception as exc:
        print(f"Gemini generation failed, using retrieved context fallback: {exc}")
        answer = _build_context_fallback_answer(results)
    _log_query_if_available(question=question, answer=answer, results=results, started_at=started_at)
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


def _build_context_fallback_answer(results: list[SearchResult]) -> str:
    snippets = [_shorten_result_text(result.text) for result in results[:3]]
    if not snippets:
        return "В базе знаний компании нет информации, чтобы ответить на этот вопрос."

    return "Нашел в базе знаний такие данные:\n\n" + "\n\n".join(
        f"{index}. {snippet}" for index, snippet in enumerate(snippets, start=1)
    )


def _shorten_result_text(text: str, max_chars: int = 700) -> str:
    normalized = " ".join(line.strip() for line in text.splitlines() if line.strip())
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max_chars - 1].rstrip() + "…"


def _log_query_if_available(
    *,
    question: str,
    answer: str,
    results: list[SearchResult],
    started_at: float,
) -> None:
    try:
        from db.query_logs import log_query

        log_query(question=question, answer=answer, retrieved_results=results, started_at=started_at)
    except Exception as exc:
        print(f"Query log skipped: {exc}")
