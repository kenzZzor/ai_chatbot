from __future__ import annotations

import asyncio
import os

import config  # noqa: F401
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from google.genai import errors

from ai.llm import answer_question
from ingest.startup import refresh_knowledge_base_from_env


dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message) -> None:
    await message.answer("Напишите вопрос о компании, и я отвечу по базе знаний.")


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    try:
        answer, _ = answer_question(message.text or "")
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
