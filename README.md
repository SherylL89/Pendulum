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
export JWT_SECRET="$(openssl rand -hex 32)"
alembic upgrade head      # creates/updates the schema (pendulum.db by default)
python seed.py            # adds sample data
uvicorn main:app --reload # http://localhost:8000 (docs at /docs)

# 2. Frontend (new terminal)
cd apps/web
npm install
npm run dev               # http://localhost:3000
```

The web client must send the bearer header described below to access protected data.

## Quick start (Docker)

```bash
cp .env.example .env      # set JWT_SECRET using openssl rand -hex 32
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

**Enrichment** runs at the end of every `python -m cli collect`. An enrichment error is reported
but does not fail the collection. To run it by hand, use `python -m enrich` (from `apps/api`).
It picks up new products and keyword fallbacks; Claude results are kept unless you pass
`--changed` (inputs differ from those stored in `products.enrichment_inputs`) or `--force`.

### API sessions and tenancy

Set a stable, random `JWT_SECRET` of at least 32 bytes and list trusted browser origins
in `ALLOWED_ORIGINS` (comma-separated, defaults to http://localhost:3000). Changing the
secret invalidates all sessions.

1. POST JSON with `email` and `password` to `/auth/register`. Passwords must have at
   least 12 characters after trimming and fit in 72 UTF-8 bytes. Signups create a new
   tenant with a member account. Existing seed and invited users have no password and
   cannot log in until an operator provisions a bcrypt hash.
2. POST the same JSON to `/auth/login`. Copy the response's `Authorization` header
   unchanged into subsequent requests. The bearer JWT expires after seven days.
   Both endpoints return only the profile in JSON. Use HTTPS and redact authorization headers.
3. GET `/auth/me` to check the current profile. Only signup, login, digest opt-out, GET `/health`,
   `/docs` and `/openapi.json` are public. Viewers can read, members can also write.
   Reserve `admin` for trusted operators because `/admin/*` changes shared market
   data. Assign roles directly in the database. Role changes apply on the next request.

Run `alembic upgrade head` as the schema owner before deploying. Legacy private rows
belong to tenant 1. `POST /newsletters/poll` works only for the tenant in
`INBOX_TENANT_ID`. Market products and prices remain shared.

For production PostgreSQL, run the API under a separate non-owner role without
superuser or BYPASSRLS privileges. Grant only required table operations and sequence
usage, including the tenant ID sequence. Run migrations separately and start the API
with `uvicorn main:app --host 0.0.0.0 --port 8000`. The local Compose example uses
one database owner for migrations and runtime, which bypasses PostgreSQL row security.
Give collectors a separate role with access only to shared market tables.
Unless `VECTOR_DATABASE_URL` points elsewhere, also create the similarity table once as the
owner, with `python -c "import embeddings; embeddings.ensure_schema()"`, and grant the API role
`SELECT, INSERT, UPDATE` on `product_embeddings`. Without it `/products/{id}/similar` returns 500.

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
duration in seconds. Collection reports per-source status and item counts and
the enrichment result, and exits 1 for partial or failed runs or no live results. Diagnostics go to
stderr. Exit 0 means success.

The watchdog exits 1 if there are no active sources, the query fails, or any
active source has never completed successfully or last succeeded more than
26 hours ago. `GET /health/freshness` reports the same to `admin` sessions. Alert on HTTP errors, an empty array, or any
`overdue: true`. Each entry includes the canonical `source` URL and `last_run`
completion timestamp (null for no success). The API starts no scheduler.
IMAP and weekly trends remain manual until separately scheduled.

## Signals and derived views

Migration `0007_signals` derives three views from complete collection runs. Partial and
failed runs never create a change, they only widen the interval in which it happened.

| View | Contents |
|---|---|
| `availability_transitions` | Restocks, sellouts and delistings per variant, with the uncertainty interval |
| `demand_signals` | Signal type and confidence per product and day, looking back 14 days |
| `daily_source_category_agg` | Product counts, average price, markdown share, new and delisted products |

They are observed availability changes and demand inferred from them, not units sold.

| Confidence | Rule |
|---|---|
| High | At least two sizes sold out, then at least two of those restocked, all without markdown |
| Medium | At least two sizes sold out without markdown |
| Low | One size, a restock without a preceding broad sellout, or any markdown |

On PostgreSQL these are materialized views. Collection and enrichment refresh them through
`refresh_derived_views()`, and a failed refresh makes `python -m cli collect` exit 1.
On SQLite they are plain views. Restricted roles need these grants, plus `SELECT` on
`watchlists` and `watchlist_sources` for the API:

```sql
GRANT SELECT ON availability_transitions, demand_signals, daily_source_category_agg TO <api_role>;
GRANT EXECUTE ON FUNCTION refresh_derived_views() TO <collector_role>;
```

`GET /signals` (filters: `confidence`, `signal_type`, `brand`, `category`; `sort=date|confidence`)
and `GET /signals/{product_id}` cover only sources on the tenant's active watchlists. There is
no screen for managing watchlists yet, so add them in SQL as the schema owner:

```sql
INSERT INTO watchlists (tenant_id) VALUES (<tenant_id>) RETURNING id;
INSERT INTO watchlist_sources (watchlist_id, source_id) VALUES (<watchlist_id>, <source_id>);
```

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

### Daily and weekly digests

Run `alembic upgrade head` before starting the API or cron. Configure the API and
cron with the same `JWT_SECRET`, an HTTPS `PUBLIC_API_URL` pointing to the API,
`FROM_EMAIL`, `SMTP_HOST`, and optionally `SMTP_USER` and `SMTP_PASSWORD`.
Port 587 uses STARTTLS. Set `SMTP_PORT=465` for implicit TLS. The signed unsubscribe
link opens a confirmation form. Submitting it disables both scheduled emails for
that user. Rotating the signing key invalidates existing links.

Schedule these commands from `apps/api` after the day's UTC collection, which
includes enrichment. Run the second command once a week, for example on Monday.

```sh
python -m cli digest-daily
python -m cli digest-weekly
```

Each invocation sends once to every password-enabled user who has not opted
out. There is no separate tenant status in this schema. Check the JSON counts
and nonzero exit status for failures. Re-running sends again to successful
recipients. For a non-owner PostgreSQL cron role, grant read access to market
and watchlist data and users, plus `GRANT EXECUTE ON FUNCTION digest_tenant_ids()
TO digest_cron`. The function lists tenant IDs only. Each tenant's users and
watchlists are read in a separate RLS-scoped session.

Populate `watchlists(tenant_id, active)` and `watchlist_sources(watchlist_id,
source_id)` with shared source IDs during onboarding. Highlights use the union
of active lists and active sources. An empty watchlist stays empty. The daily
summary uses today's complete UTC runs and yesterday's complete runs for
comparisons. First sightings do not imply product launches. Weekly summaries
compare the first and last observations of each source and category across
seven UTC dates, keeping currencies separate. Until the Phase 5 derived
relations are installed, the queries derive metrics from complete snapshots.

For a bearer-authenticated preview, call `GET /digest/preview?cadence=daily` or
`GET /digest/preview?cadence=weekly` (default). Members and admins can call
`POST /digest/send-test` with the same query parameter. Tests always go to
the current account, even if scheduled mail is disabled.
