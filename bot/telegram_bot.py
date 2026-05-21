from __future__ import annotations

import asyncio
import os

import config  # noqa: F401
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from google.genai import errors

from ai.llm import answer_question
from ai.paint_calculator import maybe_calculate_paint, maybe_calculate_paint_followup
from ingest.startup import refresh_knowledge_base_from_env


dp = Dispatcher()
_pending_paint_area_chat_ids: set[int] = set()


@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer("Напишите вопрос о компании, и я отвечу по базе знаний.")


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    chat_id = message.chat.id
    text = message.text or ""

    try:
        if chat_id in _pending_paint_area_chat_ids:
            paint_calculation = maybe_calculate_paint_followup(text)
            if paint_calculation is not None:
                _pending_paint_area_chat_ids.discard(chat_id)
                await message.answer(paint_calculation.answer)
                return

        paint_calculation = maybe_calculate_paint(text)
        if paint_calculation is not None:
            if paint_calculation.awaiting_area:
                _pending_paint_area_chat_ids.add(chat_id)
            else:
                _pending_paint_area_chat_ids.discard(chat_id)
            await message.answer(paint_calculation.answer)
            return

        answer, _ = answer_question(text)
        _pending_paint_area_chat_ids.discard(chat_id)
    except errors.APIError as exc:
        print(f"Failed to process message: {exc}")
        if exc.code == 429 or 500 <= exc.code < 600:
            answer = "Gemini сейчас перегружен или временно недоступен. Повторите вопрос через минуту."
        else:
            answer = "Не получилось обработать вопрос. Проверьте терминал с ботом и настройки API."
    except Exception as exc:
        print(f"Failed to process message: {exc}")
        answer = "Не получилось обработать вопрос. Проверьте терминал с ботом и настройки API."

    await message.answer(answer)


async def main() -> None:
    refreshed_pages = refresh_knowledge_base_from_env()
    if refreshed_pages is not None:
        print(f"Knowledge base refreshed from website. Pages: {refreshed_pages}")

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN environment variable.")

    bot = Bot(token=token)
    print("Telegram bot started. Waiting for messages...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
