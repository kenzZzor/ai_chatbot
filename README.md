# Company RAG Chatbot

Минимальный MVP схемы:

```text
вопрос -> поиск по базе знаний компании -> Gemini -> ответ
```

Модель не обучается. Текст компании лежит в `data/company_info.txt`, а embedding-индекс автоматически сохраняется в `data/vector_store.json`.

База знаний автоматически заполняется с сайта при запуске проекта, если в `.env` задан `COMPANY_WEBSITE_URL`.

Минус данной реализации: у Google embedding API есть ограничение на размер batch-запроса в 100 элементов. Поэтому по умолчанию `COMPANY_KB_MAX_CHUNKS=90`, чтобы держаться ниже лимита. Теоретически можно развернуть свою embedding-модель через LM Studio или похожий локальный стек. Она может быть слабее или медленнее, но это уже зависит от железа, на котором запускается проект.

## Что кэшируется

```text
data/company_info.txt      -> файл на диске
data/vector_store.json     -> файл на диске + кэш индекса в памяти после первого запроса
Gemini client              -> кэшируется в памяти
```

При первом вопросе индекс проверяется и загружается в память. Следующие вопросы не читают `vector_store.json` заново из диска, пока процесс бота/API не перезапущен.

Для временных ошибок Gemini (`429`, `503`, другие `5xx`) добавлены повторные попытки с увеличением задержки. Если Gemini всё равно недоступен, Telegram-бот отправит пользователю понятное сообщение о временной перегрузке.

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

GEMINI_API_MAX_ATTEMPTS=4
GEMINI_API_RETRY_BASE_SECONDS=1.0
```

Если `COMPANY_WEBSITE_URL` задан, при запуске `main.py`, FastAPI или Telegram-бота база знаний автоматически обновится с сайта.

## Запуск через консоль

```bash
python main.py
```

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

## Сбор базы знаний с сайта

Автоматически при старте:

```text
COMPANY_WEBSITE_URL=https://example.com
```

И затем обычный запуск:

```bash
python main.py
```

Или вручную одной командой:

```bash
python -m ingest.website https://example.com --max-pages 20
```

`20` страниц выбрано как практичный лимит для MVP, чтобы не получить слишком много чанков и не упереться в batch-лимит Google.

Что делает команда:

```text
скачивает HTML страниц сайта
-> удаляет script/style/form/svg и технические блоки
-> вытаскивает читаемый текст
-> сохраняет результат в data/company_info.txt
```

После изменения `data/company_info.txt` embedding-индекс пересоберется автоматически при следующем вопросе.

## Как обновить знания

Вариант 1: измените `data/company_info.txt` вручную.

Вариант 2: пересоберите его с сайта:

```bash
python -m ingest.website https://example.com --max-pages 20
```

При следующем вопросе индекс пересоберется автоматически и обновится в памяти.
