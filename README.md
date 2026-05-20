# Company RAG Chatbot

Минус данной реализации ограничение чанков у google в размере 100.
Но можно через LLM Studio по идее развернуть свою модельку, будет она немного слабее, но оно зависит от железа на котором запускается. 

Минимальный MVP схемы:

```text
вопрос -> поиск по базе знаний компании -> Gemini -> ответ
```

Модель не обучается. Текст компании лежит в `data/company_info.txt`, а embedding-индекс автоматически сохраняется в `data/vector_store.json`.

Заполняется база знаний автоматический при запуске проекта 

## Установка

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Заполните `.env`:

```text
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-2.5-flash
GEMINI_EMBEDDING_MODEL=gemini-embedding-001
TELEGRAM_BOT_TOKEN=...
COMPANY_WEBSITE_URL=https://site-company.kz
COMPANY_KB_MAX_PAGES=20
COMPANY_CHUNK_MAX_CHARS=3000
COMPANY_KB_MAX_CHUNKS=90
```

Если `COMPANY_WEBSITE_URL` задан, при запуске `main.py`, FastAPI или Telegram-бота база знаний автоматически обновится с сайта.

## Запуск через консоль

```bash
python main.py

python -m bot.telegram_bot   
```

## Сбор базы знаний с сайта

Автоматически при старте:

```bash
COMPANY_WEBSITE_URL
```

И затем обычный запуск:

```bash
python main.py
```

Или вручную одной командой:

```bash
python -m ingest.website https://example.com --max-pages 20 (20-из за ограничений google в 100 чанков)
```

Что делает команда:

```text
скачивает HTML страниц сайта
-> удаляет script/style/form/svg и технические блоки
-> вытаскивает читаемый текст
-> сохраняет результат в data/company_info.txt
```

После изменения `data/company_info.txt` embedding-индекс пересоберется автоматически при следующем вопросе.

## Запуск API

```bash
uvicorn app:app --reload
```

Проверка:

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"Где находится офис?"}'
```

## Запуск Telegram-бота

```bash
python -m bot.telegram_bot
```

## Как обновить знания

```bash
python -m ingest.website https://example.com --max-pages 20
```

При следующем вопросе индекс пересоберется автоматически.
