# Ledgerline

Independent day-one project: import public **BTC-USD** history into PostgreSQL, chart a date window, and stream a **descriptive** LLM narration grounded only in the visible series. No trading recommendations.

## Stack

| Layer | Choice |
|-------|--------|
| Frontend | Next.js 15, TypeScript, Tailwind, Recharts |
| Backend | Python 3.12, FastAPI |
| Data | PostgreSQL 16 |
| Cache / jobs | Redis 7 (price query cache + import queue) |
| Prices | CoinGecko public `market_chart` API (historical; no tick stream) |
| AI | OpenAI Chat Completions streaming, or deterministic fallback |
| CI | GitHub Actions — pytest + frontend typecheck/lint/build |

## Quick start (Docker Compose)

```bash
cp .env.example .env   # optional OPENAI_API_KEY
docker compose up --build
```

- Web: http://localhost:3000  
- API: http://localhost:8001/docs  
- Postgres: `localhost:5433` (`crypto` / `crypto` / db `crypto`)  
- Redis: `localhost:6379`  
- Worker: background import consumer (+ optional daily scheduled enqueue)

Host ports default to **3000 / 8001 / 5433** so they do not clash with other local stacks on 8000/5432. Override in `docker-compose.yml` if needed.

In the UI, click **Import 365d history** (enqueues a job; UI polls status), set a date window, then **Explain window**.

### LLM key (`OPENAI_API_KEY`)

| Env var | Required | Default | Purpose |
|---------|----------|---------|---------|
| `OPENAI_API_KEY` | for live model streaming | _(empty)_ | OpenAI Chat Completions auth |
| `OPENAI_MODEL` | no | `gpt-4o-mini` | Model id for `/api/explain/stream` |

Without `OPENAI_API_KEY`, `/api/explain/stream` still works: it streams a deterministic narration built from the filtered stats/sample points (chunked SSE). Response header `X-Explanation-Source` is `fallback` or `openai`.

To use a real model:

```bash
# .env (never commit real keys)
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
docker compose up --build api
```

Live stream smoke check (prints a short redacted snippet; no secrets):

```bash
cd backend
export OPENAI_API_KEY=sk-...   # or rely on Cloud Agent / shell env
PYTHONPATH=. python scripts/verify_openai_stream.py --out /tmp/openai-snippet.txt
```

The system prompt forbids trading advice; the user prompt includes only the current window’s stats and sample closes.

### Redis / jobs env

| Env var | Default | Purpose |
|---------|---------|---------|
| `REDIS_URL` | `redis://localhost:6379/0` | Cache + import queue |
| `CACHE_TTL_SECONDS` | `300` | Price query cache TTL |
| `IMPORT_MAX_ATTEMPTS` | `3` | Job retries before `failed` |
| `ENABLE_SCHEDULED_IMPORT` | `true` | Worker enqueues one daily import |
| `SCHEDULED_IMPORT_HOUR_UTC` | `6` | UTC hour for daily enqueue |
| `SCHEDULED_IMPORT_DAYS` | `365` | Days fetched on schedule |

### Rate limits + OpenAI request budget

| Env var | Default | Purpose |
|---------|---------|---------|
| `RATE_LIMIT_ENABLED` | `true` | Per-IP API rate limits |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | `60` | General API RPM (0 disables) |
| `RATE_LIMIT_EXPLAIN_PER_MINUTE` | `6` | `/api/explain/*` RPM |
| `RATE_LIMIT_IMPORT_PER_MINUTE` | `3` | `/api/import*` RPM |
| `OPENAI_MAX_REQUESTS_PER_DAY` | `50` | App-level OpenAI call cap/day (0 disables) |
| `OPENAI_MAX_REQUESTS_PER_MONTH` | `400` | App-level OpenAI call cap/month |

Over-limit API calls return **429**. Exhausted OpenAI budget uses the deterministic fallback narration (no OpenAI request). Also set a separate usage limit in the OpenAI dashboard.

## Local development

### Database + Redis

```bash
docker compose up -d db redis
```

### API

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg2://crypto:crypto@localhost:5433/crypto
export REDIS_URL=redis://localhost:6379/0
export CORS_ORIGINS=http://localhost:3000
uvicorn app.main:app --reload --port 8001
```

### Worker

```bash
cd backend && source .venv/bin/activate
DATABASE_URL=postgresql+psycopg2://crypto:crypto@localhost:5433/crypto \
  REDIS_URL=redis://localhost:6379/0 \
  PYTHONPATH=. python -m app.worker
```

Enqueue an import (async job):

```bash
curl -X POST 'http://localhost:8001/api/import?days=365'
# → {"job_id":"...","status":"pending","days":365}
curl 'http://localhost:8001/api/import/jobs/<job_id>'
```

Synchronous import (tests / debugging):

```bash
curl -X POST 'http://localhost:8001/api/import?days=365&sync=true'
```

### Frontend

```bash
cd frontend
npm install
export NEXT_PUBLIC_API_BASE_URL=http://localhost:8001
npm run dev
```

Open http://localhost:3000

## Tests

```bash
cd backend
source .venv/bin/activate
PYTHONPATH=. pytest -q
```

Covers CoinGecko parsing/upsert (duplicate-safe), price filters, stats, async import jobs + retries, Redis cache hit/miss + invalidation, and SSE explain fallback/OpenAI mocks.

Cache microbench (in-process SQLite + FakeRedis — not production RTT):

```bash
PYTHONPATH=. python scripts/measure_cache.py
```

## API surface

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Liveness |
| `POST` | `/api/import?days=365` | Enqueue background import (job status + retries) |
| `POST` | `/api/import?days=365&sync=true` | Inline import (debug/tests) |
| `GET` | `/api/import/jobs/{id}` | Job status / result |
| `GET` | `/api/prices?start=&end=` | Series for chart (`X-Cache: HIT\|MISS`) |
| `GET` | `/api/prices/stats?start=&end=` | Window stats |
| `POST` | `/api/explain/stream` | SSE narration (`data:` chunks, ends with `[DONE]`) |

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs on every pull request:

- Backend `pytest`
- Frontend `typecheck`, `lint`, and `build`

## Notes

- **CoinGecko from Docker:** some environments block container egress to CoinGecko (`Network is unreachable`). Use `sync=true` from a host with egress, or ensure the worker container can reach the public internet.
- **No live tick prices** — historical daily closes only.
- Upserts are duplicate-safe on `(symbol, price_date)`.

## Project framing

Independent portfolio project — descriptive analytics only, not production trading software.
