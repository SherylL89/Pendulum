# Pendulum — Smart Fashion Planning

Trend forecasting tool for fashion teams: track competitor products, prices and promotions, analyze consumer feedback, and generate AI-powered trend reports and design directions.

Recreated from the original Figma wireframes with a modern full-stack + AI architecture.

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 14, TypeScript, Tailwind CSS, Recharts |
| Backend | FastAPI, SQLAlchemy, Pydantic |
| Database | SQLite (dev default) / Postgres + pgvector (docker) |
| AI | Anthropic Claude API (sentiment, image tagging, trend reports) |

## Quick start (no Docker)

```bash
# 1. Backend
cd apps/api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head      # creates/updates the schema (pendulum.db by default)
python seed.py            # adds sample data
uvicorn main:app --reload # http://localhost:8000 (docs at /docs)

# 2. Frontend (new terminal)
cd apps/web
npm install
npm run dev               # http://localhost:3000
```

The web app works even without the API running — it falls back to built-in mock data. With the API up you get live data from the seed.

## Quick start (Docker)

```bash
cp .env.example .env      # optionally add ANTHROPIC_API_KEY
docker compose up --build # web :3000, api :8000, postgres :5432
```

## AI & data features

Most features degrade gracefully without keys. Prices and review sentiment are never
synthesized: a failed scrape is logged and writes nothing, and missing sentiment is empty.

| Feature | Powered by | Env vars |
|---|---|---|
| Feedback sentiment (cached per product) | Claude | `ANTHROPIC_API_KEY` |
| Image tagging (Find Similar upload) | Claude vision | `ANTHROPIC_API_KEY` |
| Trend agent (gather → draft → verify → publish, retries) | Claude | `ANTHROPIC_API_KEY` |
| Vector similarity search | pgvector + Voyage/OpenAI embeddings | `VECTOR_DATABASE_URL`, `VOYAGE_API_KEY` |
| Daily collection (Shopify `/products.json`, v2 schema) | httpx, no AI | `SCRAPE_SOURCES` |
| Product normalization (category, material, color, print) after collection | Claude, else retryable keyword rules | `ANTHROPIC_API_KEY` |
| Newsletter inbox ingestion + classification | IMAP + Claude | `IMAP_HOST/USER/PASSWORD` |
| Product images | Cloudflare R2 | `R2_*` |

See `.env.example` for the full list. Recommended production setup: AWS RDS for
`DATABASE_URL`, Supabase for `VECTOR_DATABASE_URL` (run `POST /admin/backfill-embeddings`
once after connecting), Cloudflare R2 for images.

**Ops endpoints:** `POST /admin/snapshot` (manual ingestion run), `POST /newsletters/poll`
(IMAP fetch), `POST /admin/backfill-embeddings`, `POST /admin/enrich`.

**Enrichment** is meant to follow every collection: schedule `python -m enrich` (from `apps/api`)
after it, or call `enrich.run()` from the collection command.
It picks up new products and keyword fallbacks; Claude results are kept unless you pass
`--changed` (inputs differ from those stored in `products.enrichment_inputs`) or `--force`.

All writes (`POST`), `/admin/*`, `/health/db`, `/health/freshness` and `/products/{id}/similar` require an `X-Admin-Secret` header
matching the `ADMIN_SECRET` env var; without that variable they return 503.

**Seeding is safe:** `python seed.py` refuses to touch a non-empty database; use
`--reset` only when you intend to wipe scraped history.

## Daily collection and missed-run alerts

Create two independent managed cron jobs using the API image near PostgreSQL.
Override the image command with the commands below, running from `/app`
(`apps/api` locally). Apply `alembic upgrade head` before the first run.
Inject the API's `DATABASE_URL` into both jobs and set `SCRAPE_SOURCES` on
the collector using the JSON format in `.env.example`.

| UTC schedule | Command |
|---|---|
| `0 6 * * *` | `python -m cli collect` |
| `15 * * * *` | `python -m cli freshness` |

Enable email or on-call notifications for nonzero exits and missed starts on
both jobs. Keep the hourly check independent so a skipped daily job still
triggers an alert. Each command writes a JSON report to stdout with total
duration in seconds. Collection reports per-source status and item counts,
and exits 1 for partial or failed runs or no live results. Diagnostics go to
stderr. Exit 0 means success.

The watchdog exits 1 if there are no active sources, the query fails, or any
active source has never completed successfully or last succeeded more than
26 hours ago. External HTTP monitors can instead poll `GET /health/freshness`
with `X-Admin-Secret`. Alert on HTTP errors, an empty array, or any
`overdue: true`. Each entry includes the canonical `source` URL and `last_run`
completion timestamp (null for no success). The API starts no scheduler.
IMAP and weekly trends remain manual until separately scheduled.

## Repo layout

```
apps/
  web/   Next.js frontend
  api/   FastAPI backend + seed data
infra/   (reserved) deploy configs
```

## Push to GitHub

```bash
git remote add origin https://github.com/<you>/pendulum.git
git push -u origin main
```
