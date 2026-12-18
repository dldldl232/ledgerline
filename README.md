# Ledgerline

Independent day-one project: import public **BTC-USD** history into PostgreSQL, chart a date window, and stream a **descriptive** LLM narration grounded only in the visible series. No trading recommendations.

## Stack

| Layer | Choice |
|-------|--------|
| Frontend | Next.js 15, TypeScript, Tailwind, Recharts |
| Backend | Python 3.12, FastAPI |
| Data | PostgreSQL 16 |
| Prices | CoinGecko public `market_chart` API |
| AI | OpenAI Chat Completions streaming, or deterministic fallback |

## Quick start (Docker Compose)

```bash
cp .env.example .env   # optional OPENAI_API_KEY
docker compose up --build
```

- Web: http://localhost:3000  
- API: http://localhost:8001/docs  
- Postgres: `localhost:5433` (`crypto` / `crypto` / db `crypto`)

Host ports default to **3000 / 8001 / 5433** so they do not clash with other local stacks on 8000/5432. Override in `docker-compose.yml` if needed.

In the UI, click **Import 365d history**, set a date window, then **Explain window**.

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

## Local development

### Database

```bash
docker compose up -d db
```

### API

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg2://crypto:crypto@localhost:5433/crypto
export CORS_ORIGINS=http://localhost:3000
uvicorn app.main:app --reload --port 8001
```

Import once:

```bash
curl -X POST 'http://localhost:8001/api/import?days=365'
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

Covers CoinGecko parsing/upsert, price query filters, stats, import endpoint, and SSE explain fallback.

## API surface

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Liveness |
| `POST` | `/api/import?days=365` | Fetch CoinGecko history → upsert |
| `GET` | `/api/prices?start=&end=` | Series for chart |
| `GET` | `/api/prices/stats?start=&end=` | Window stats |
| `POST` | `/api/explain/stream` | SSE narration (`data:` chunks, ends with `[DONE]`) |

## Notes

- **CoinGecko from Docker:** some environments block container egress to CoinGecko (`Network is unreachable`). Import still works from the host against Compose Postgres:

  ```bash
  cd backend && source .venv/bin/activate
  DATABASE_URL=postgresql+psycopg2://crypto:crypto@localhost:5433/crypto \
    PYTHONPATH=. python -c "from app.db import SessionLocal, init_db; from app.services.import_prices import import_historical_prices; init_db(); db=SessionLocal(); print(import_historical_prices(db, days=365)); db.close()"
  ```

  Or use the UI **Import 365d history** button when the API container can reach the public internet.

## Out of day-one (stubs / later)

- Redis caching for price queries  
- Scheduled / background imports  
- GitHub Actions CI  

See notes in this README; not implemented in the MVP.

## Project framing

Independent portfolio project — descriptive analytics only, not production trading software.
