# Company RAG Chatbot

AI-чатбот, который отвечает на вопросы по базе знаний компании. Модель не обучается на данных компании: данные сайта загружаются в PostgreSQL, разбиваются на chunks, превращаются в embeddings и используются в RAG-пайплайне.

```text
вопрос пользователя
  -> embedding вопроса
  -> PostgreSQL + pgvector retrieval
  -> контекст из chunks
  -> Gemini
  -> ответ по базе знаний
```

## Текущая архитектура

```text
FastAPI / Telegram / CLI
        |
        v
ai.llm.answer_question()
        |
        v
ai.retrieval -> ai.db_retrieval
        |
        v
PostgreSQL + pgvector
        |
        v
Gemini generate_content()
```

Хранение базы знаний работает только через PostgreSQL. Файлового fallback больше нет.

```text
PostgreSQL  -> sources, documents, versions, chunks, embeddings, logs
pgvector    -> vector search по embeddings
Redis       -> broker/cache для Celery
Celery      -> background jobs
FastAPI     -> HTTP API
Telegram    -> отдельный bot process
Gemini      -> LLM + embeddings
```

## Возможности

- Синхронизация сайта в PostgreSQL.
- Версионирование документов через `document_versions`.
- Hash-based update: новая версия создается только при изменении normalized content.
- Хранение chunks и embeddings в БД.
- Поиск через pgvector.
- Query logging в `query_logs`.
- Извлечение HTML через `trafilatura` + fallback BeautifulSoup.
- Поддержка `robots.txt`, `sitemap.xml`, nested sitemap indexes.
- Поддержка `canonical URL`, headings, meta description, OpenGraph, JSON-LD.
- Поддержка PDF и DOCX.
- Синхронизация вакансий компании с hh.kz.
- Расчет ориентировочного объема краски по площади, слоям и инструменту.
- FastAPI endpoint `/ask`.
- Telegram bot.
- Podman Compose для Postgres, Redis, API, worker и Telegram bot.

## Требования

- Python 3.10+
- PostgreSQL с pgvector
- Redis
- Gemini API key

Для локального production-like запуска проще использовать Podman Compose.

## Установка

```bash
python3.10 -m venv .venv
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

COMPANY_WEBSITE_URL=https://centr-krasok.kz
COMPANY_KB_MAX_PAGES=50
COMPANY_CHUNK_MAX_CHARS=3000
COMPANY_KB_MAX_CHUNKS=90
COMPANY_SYNC_ON_STARTUP=false

GEMINI_API_MAX_ATTEMPTS=4
GEMINI_API_RETRY_BASE_SECONDS=1.0

DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/company_rag
REDIS_URL=redis://localhost:6379/0
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0
ADMIN_API_KEY=change-me
```

## Запуск через Podman

На macOS сначала запустите Podman VM:

```bash
podman machine init
podman machine start
podman info
```

Если machine уже создана, `podman machine init` повторно выполнять не нужно.

Для этого проекта используйте `podman-compose`. Если он еще не установлен:

```bash
brew install podman-compose
```

Соберите и запустите сервисы:

```bash
podman-compose up --build -d
```

Примените миграции:

```bash
podman-compose exec api alembic upgrade head
```

Загрузите сайт в базу знаний:

```bash
podman-compose exec api python -m ingest.sync https://centr-krasok.kz --max-pages 50
```

Загрузите вакансии компании с hh.kz:

```bash
podman-compose run --rm -T api python -m ingest.hh --employer-id 3943302 --area 160 --max-vacancies 20
```

API будет доступен на:

```text
http://127.0.0.1:8000
```

Telegram-бот запускается отдельным сервисом:

```bash
podman-compose up -d bot
```

Для него должен быть заполнен `TELEGRAM_BOT_TOKEN`.

Проверка готовности:

```bash
curl http://127.0.0.1:8000/ready
```

## Запуск без контейнеров

Поднимите PostgreSQL + pgvector и Redis самостоятельно, затем:

```bash
alembic upgrade head
python -m ingest.sync https://centr-krasok.kz --max-pages 50
uvicorn app:app --reload
```

## API

Healthcheck:

```bash
curl http://127.0.0.1:8000/health
```

Readiness check:

```bash
curl http://127.0.0.1:8000/ready
```

Задать вопрос:

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"Где находится офис?"}'
```

Запустить sync через API:

```bash
curl -X POST http://127.0.0.1:8000/admin/sync \
  -H "Content-Type: application/json" \
  -H "X-Admin-Api-Key: $ADMIN_API_KEY" \
  -d '{"url":"https://centr-krasok.kz","max_pages":50}'
```

`/admin/sync` защищен через `ADMIN_API_KEY`.

## Telegram Bot

Через Podman Compose:

```bash
podman-compose up -d bot
podman logs -f ai__chatbot_bot_1
```

Локально без контейнера:

```bash
python -m bot.telegram_bot
```

Перед запуском задайте `TELEGRAM_BOT_TOKEN`.

## CLI

```bash
python main.py
```

CLI задаст один вопрос в терминале и выведет ответ вместе с найденными фрагментами.

## Ingestion Pipeline

Основная команда:

```bash
python -m ingest.sync https://centr-krasok.kz --max-pages 50
```

Что делает sync:

```text
1. читает robots.txt
2. добавляет URL из sitemap.xml
3. обходит внутренние HTML/PDF/DOCX ссылки
4. извлекает читаемый текст
5. извлекает metadata и structured data
6. считает raw_hash и normalized_hash
7. создает/обновляет documents
8. создает новую document_version при изменении текста
9. режет текст на chunks
10. создает embeddings
11. сохраняет все в PostgreSQL
```

Диагностический запуск парсера без записи в БД:

```bash
python -m ingest.website https://centr-krasok.kz --max-pages 20
```

Загрузка вакансий компании с hh.kz:

```bash
podman-compose run --rm -T api python -m ingest.hh --employer-id 3943302 --area 160 --max-vacancies 20
```

`area=160` соответствует Алматы на hh.kz.

## Расчет краски

Бот умеет считать ориентировочный объем краски без перехода на сайт. Примеры:

```text
рассчитай краску на 42 м2 валиком в 2 слоя
сколько краски нужно на 30 м² кистью
расход краски для 4х5 м краскопультом
```

Если пользователь не указал площадь, бот попросит площадь в м². По умолчанию используются 2 слоя, валик и средний расход 1 л на 10 м² на слой. Для кисти и краскопульта добавляется запас на потери.

## Что извлекается с сайта

Для HTML:

```text
title
canonical_url
meta description
keywords
OpenGraph title/description/type
h1/h2/h3 headings
JSON-LD
image alt/title
ETag / Last-Modified / Content-Type / Content-Length
clean text
```

Для файлов:

```text
PDF  -> text extraction через pypdf
DOCX -> paragraphs + table cells через python-docx
```

Неподдерживаемые binary-файлы вроде изображений, архивов и xlsx сейчас пропускаются.

## База данных

Миграции находятся в:

```text
alembic/versions
```

Применить миграции:

```bash
alembic upgrade head
```

Основные таблицы:

```text
sources              источники данных
crawl_runs           история синхронизаций
documents            страницы/файлы
document_versions    версии очищенного текста
chunks               чанки текста + tsvector
embeddings           embedding-вектора pgvector
conversations        диалоги
messages             сообщения
query_logs           логи вопросов/ответов/retrieval
response_cache       persistent cache
```

## Background Worker

Celery worker запускается через Podman Compose:

```bash
podman-compose up -d worker
```

Локально:

```bash
celery -A workers.celery_app.celery_app worker --loglevel=INFO
```

## Важные настройки

```text
COMPANY_KB_MAX_PAGES       лимит страниц за sync
COMPANY_CHUNK_MAX_CHARS    максимальный размер chunk
COMPANY_KB_MAX_CHUNKS      лимит chunks на документ/текст
COMPANY_SYNC_ON_STARTUP    запускать sync при старте приложения
DATABASE_URL               PostgreSQL connection string
ADMIN_API_KEY              ключ для admin endpoints
```

Для production держите:

```text
COMPANY_SYNC_ON_STARTUP=false
```

И запускайте sync отдельно: через worker, cron, CI job или admin endpoint.

## Проверка проекта

Синтаксическая проверка:

```bash
find . \( -path './.venv' -o -path './.git' -o -path './.idea' -o -path './__pycache__' \) -prune -o -name '*.py' -print | xargs python3 -m py_compile
```

Проверка игнорируемых файлов:

```bash
git status --ignored --short
```

В GitHub не должны попадать `.env`, `.venv/`, `__pycache__/`, `.idea/`, локальные БД, `data/`, логи, coverage-отчеты и локальные volume-директории. Если IDE-файлы уже были добавлены в индекс, уберите их из Git без удаления с диска:

```bash
git rm --cached -r .idea
```

Проверка статуса БД:

```bash
curl http://127.0.0.1:8000/ready
```

## Troubleshooting

Если `/ask` возвращает ошибку про `DATABASE_URL`, значит БД не настроена или приложение не видит `.env`.

Если `/ask` возвращает ошибку pgvector, проверьте миграции:

```bash
alembic upgrade head
```

Если база знаний пустая, сначала выполните:

```bash
python -m ingest.sync https://centr-krasok.kz --max-pages 50
```

Если Gemini возвращает `429` или `5xx`, приложение выполнит retry с backoff. При частых лимитах уменьшите `COMPANY_KB_MAX_PAGES` или запускайте sync реже.

Если API работает, но Telegram-бот не отвечает:

```bash
grep -q '^TELEGRAM_BOT_TOKEN=' .env && echo "TELEGRAM_BOT_TOKEN is set"
podman-compose up -d bot
podman logs -f ai__chatbot_bot_1
```

Если Podman пишет `Cannot connect to Podman`:

```bash
podman machine list
podman machine start podman-machine-default
podman system connection list
```

Если machine сразу переходит в `stopped`, пересоздайте ее:

```bash
podman machine stop podman-machine-default
podman machine rm podman-machine-default
podman machine init
podman machine start
```
