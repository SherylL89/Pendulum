# Pendulum — Smart Fashion Planning

Trend forecasting tool for fashion teams: track competitor products, prices, promotions and availability, and generate AI-powered trend reports and design directions.

Recreated from the original Figma wireframes with a modern full-stack + AI architecture.

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 14, TypeScript, Tailwind CSS, Recharts |
| Backend | FastAPI, SQLAlchemy, Pydantic |
| Database | SQLite (dev default) / Postgres + pgvector (docker) |
| AI | Anthropic Claude API (product normalization, image tagging, trend reports) |

## Quick start (no Docker)

Needs Python 3.12 and Node 20. Without `DATABASE_URL` the API uses SQLite (`apps/api/pendulum.db`).

```bash
# 1. Backend
cd apps/api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export JWT_SECRET="$(openssl rand -hex 32)"
export SCRAPE_SOURCES='[{"url":"https://brand.com/products.json","currency":"USD"}]'
alembic upgrade head      # creates or updates the schema
python -m cli collect     # registers the stores and records today's products and prices
uvicorn main:app --reload # http://localhost:8000 (docs at /docs)

# 2. Frontend (new terminal)
cd apps/web
npm install
npm run dev               # http://localhost:3000
```

Replace `brand.com` with a Shopify store whose `/products.json` is public and that you are allowed
to collect. Then open http://localhost:3000/register, create an account and enter the same store
in the Competitors step. Setup only accepts registered stores. To add any other Shopify store, use
the Watchlists page: it checks the store and the next collection picks it up. The Free plan covers
three stores and two people, see [Plans and billing](#plans-and-billing).

The dashboard shows only collected data, so it starts with one day. Price changes, availability
changes and demand signals need at least two daily runs.

## Quick start (Docker)

```bash
cp .env.example .env      # set JWT_SECRET (openssl rand -hex 32) and SCRAPE_SOURCES
docker compose up --build -d # web :3000, api :8000, postgres :5432
docker compose exec api python -m cli collect
```

The API container applies migrations on start. Then register as above.

### Optional setup

- **Operator access:** register, look up your tenant with `SELECT tenant_id FROM users WHERE email = '<you>'`,
  and set `OPERATOR_TENANT_ID` to it.
- **Team invites:** set `SMTP_HOST`, `FROM_EMAIL` and `PUBLIC_WEB_URL`. Without them people are added, but
  get no link to choose a password.
- **Paid plans:** see [Plans and billing](#plans-and-billing). Everyone stays on Free without Stripe.
- **Your own sales:** see [Shopify store connection](#shopify-store-connection).
- **Finding more stores:** see [Shopify discovery](#shopify-discovery).

Restart the API after changing its environment.

## Environment variables

The API and CLI read the process environment. Only Docker Compose loads `.env`.

| Variable | Needed | Purpose |
|---|---|---|
| `DATABASE_URL` | Production | PostgreSQL 16 connection string. Defaults to local SQLite; Compose sets it |
| `JWT_SECRET` | Always | Signs sessions and unsubscribe links. At least 32 random bytes, the same on every process |
| `ALLOWED_ORIGINS` | Production | Comma-separated web origins. Defaults to `http://localhost:3000` |
| `NEXT_PUBLIC_API_URL` | Production | API address for the web app, read at build time. Defaults to `http://localhost:8000` |
| `PENDULUM_SOURCE_MARKETS` | Pricing | Optional JSON map of canonical store URLs to verified uppercase country codes, e.g. `{"https://brand.example":"US"}`. Only show a cross-store price gap for matching known markets and currencies. Otherwise show separate dated offers. |
| `SCRAPE_SOURCES` | Collection | JSON list of Shopify feeds to collect |
| `OPERATOR_TENANT_ID` | Operators | Tenant whose admins may use `/admin/*`, `/discovery/*`, `/sources/health`, `/health/db` and `/health/freshness`. Unset, nobody can |
| `SMTP_HOST`, `FROM_EMAIL`, `PUBLIC_WEB_URL` | Team invites | Email delivery and the web address its links open |
| `ANTHROPIC_API_KEY` | Optional | Claude features. Without it, products are normalized and reports written by rules |
| `LLM_DAILY_SPEND_CAP_USD` | Optional | Claude calls of all tenants stop for the day (UTC) at this spend. Defaults to 20 |
| `AGENT_MAX_TOKENS`, `AGENT_MODEL` | Optional | Tokens per trend report (120000, a sixth of them output) and its model (`claude-sonnet-4-6`) |
| `SMTP_HOST`, `FROM_EMAIL`, `PUBLIC_API_URL` | Digests only | Email delivery, see [Daily and weekly digests](#daily-and-weekly-digests) |
| `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, `ENCRYPTION_KEY`, `PUBLIC_API_URL` | Own store only | Shopify installation and sales sync, see [Shopify store connection](#shopify-store-connection) |
| `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | Optional | Port defaults to 587. Set the user and password if your server requires a login |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO` | Upgrades only | Paid plans, see [Plans and billing](#plans-and-billing) |

`.env.example` lists the rest.

## AI & data features

Most features degrade gracefully without keys. Prices are never synthesized: a failed
collection is logged and leaves the previous prices in place.

| Feature | Powered by | Env vars |
|---|---|---|
| Image tagging (Find Similar upload) | Claude vision | `ANTHROPIC_API_KEY` |
| [Trend reports](#trend-reports) with verified figures | Claude with read-only tools, else fixed rules | `ANTHROPIC_API_KEY` |
| Vector similarity search | pgvector + Voyage/OpenAI embeddings | `VECTOR_DATABASE_URL`, `VOYAGE_API_KEY` |
| Daily collection (Shopify `/products.json`, v2 schema) | `curl_cffi`, no AI | `SCRAPE_SOURCES` |
| Product normalization (category, material, color, print) after collection | Claude, else retryable keyword rules | `ANTHROPIC_API_KEY` |
| Newsletter inbox ingestion + classification | IMAP + Claude | `IMAP_HOST/USER/PASSWORD` |
| Product images | Cloudflare R2 | `R2_*` |

See `.env.example` for the full list. Recommended production setup: AWS RDS for
`DATABASE_URL`, Supabase for `VECTOR_DATABASE_URL` (run `POST /admin/backfill-embeddings`
after connecting, and again to include newly collected products), Cloudflare R2 for images.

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
   tenant with an admin account. Invited users choose a password through the emailed
   link, which works once within 7 days (`POST /team/accept`). Seeded users have no password.
2. POST the same JSON to `/auth/login`. Copy the response's `Authorization` header
   unchanged into subsequent requests. The bearer JWT expires after seven days.
   Both endpoints return only the profile in JSON. Use HTTPS and redact authorization headers.
3. GET `/auth/me` to check the current profile. Only signup, login, accepting an invite, digest opt-out,
   the signed Stripe webhook, the signed Shopify callback, GET `/health`, `/docs` and `/openapi.json` are public. Viewers can read, members can also write,
   admins also change roles and remove people. `/admin/*` and `/discovery/*` change shared market data, so they
   also require the admin's tenant to be `OPERATOR_TENANT_ID`. Role changes apply on the next request.

Run `alembic upgrade head` as the schema owner before deploying. Legacy private rows
belong to tenant 1. `POST /newsletters/poll` works only for the tenant in
`INBOX_TENANT_ID`. Market products and prices remain shared.

For production PostgreSQL, run the API under a separate non-owner role without
superuser or BYPASSRLS privileges. Grant only required table operations and sequence
usage, including the tenant ID sequence. Team and watchlist management need `INSERT` on
`sources`, `INSERT, DELETE` on `watchlist_sources`, `INSERT` on `watchlists`, and `DELETE` on `users`
and `preferences`. Run migrations separately and start the API
with `uvicorn main:app --host 0.0.0.0 --port 8000`. The local Compose example uses
one database owner for migrations and runtime, which bypasses PostgreSQL row security.
Give collectors a separate role with access only to shared market tables.
Unless `VECTOR_DATABASE_URL` points elsewhere, also create the similarity table once as the
owner, with `python -c "import embeddings; embeddings.ensure_schema()"`, and grant the API role
`SELECT, INSERT, UPDATE` on `product_v2_embeddings`. Without the table, `/products/{id}/similar`
returns products from the same category instead.

**Sample data:** `python seed.py` fills only the v1 tables, so it adds newsletters and trend
reports but nothing to the dashboard. `--reset` deletes all v1 data first, including users.

**Upgrading from v1:** v1 products, prices and reviews stay in the `v1_*` tables but are no longer
shown. Collections keep their names and start empty, because v1 products have no v2 equivalent.
Their old contents are kept in `collections.v1_product_ids`.

## Shopify discovery

After `alembic upgrade head`, signed-in members and admins can send
`{"url":"https://shop.example"}` to `POST /sources/validate`. The probe checks a public HTTPS
store's robots rules, product feed and optional metadata within ten seconds. Missing metadata
fields are null. Validation leaves the source registry and watchlists unchanged. The Watchlists page
runs the same check before adding a store.

Collection records candidates when a feed contains at least two distinct vendors.
Run these commands weekly in order from `apps/api` with the collector's database environment.
Both print JSON and can run again without duplicating candidates.

- `python -m cli discover` backfills vendors from stored products for active Shopify sources.
- `python -m cli probe-candidates` checks pending vendors at a guessed domain such as
  `realbrand.com` for Real Brand. Verify ownership before adding a matching shop.

Operators can review `GET /discovery/candidates` and retry `POST /discovery/candidates/{id}/probe`
with an optional `{"url":"https://known-store.example"}`. A missing or mismatched shop name on
a guessed domain, or an inconclusive request, leaves the candidate at `probed` for review.
Discovery never adds guessed domains to `SCRAPE_SOURCES`.

Operators can inspect `GET /sources/health`. Seven consecutive failed or partial attempts block a
source, including same-day retries. Success resets the count. After resolving the cause, set
the source status to `active`, clear `blocked_since` and reset `consecutive_failures` to zero.

## Daily collection and missed-run alerts

To collect by hand, run `python -m cli collect` from `apps/api`, or
`docker compose exec api python -m cli collect`. It collects every store in `SCRAPE_SOURCES`
and every other active Shopify store in `sources`, which includes those customers added. The run
then normalizes the products and refreshes the signals. To stop collecting a store, remove it from
`SCRAPE_SOURCES` and set its `sources.status` to `removed`.

On a single server, add the schedule with `crontab -e`. This assumes the server clock is UTC, the
repo is in `/srv/pendulum`, and `/etc/pendulum.env` holds lines such as `export JWT_SECRET='...'`:

```cron
0 6 * * *  cd /srv/pendulum/apps/api && . /etc/pendulum.env && .venv/bin/python -m cli collect >> /var/log/pendulum.log 2>&1
15 * * * * cd /srv/pendulum/apps/api && . /etc/pendulum.env && .venv/bin/python -m cli freshness >> /var/log/pendulum.log 2>&1
0 8 * * *  cd /srv/pendulum/apps/api && . /etc/pendulum.env && .venv/bin/python -m cli digest-daily >> /var/log/pendulum.log 2>&1
0 9 * * 1  cd /srv/pendulum/apps/api && . /etc/pendulum.env && .venv/bin/python -m cli digest-weekly >> /var/log/pendulum.log 2>&1
```

Leave out the digest lines if you have no SMTP server. Plain cron does not report failed runs, so
in production prefer managed cron with alerts: create two independent managed cron jobs using the API image near PostgreSQL.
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
active source last succeeded more than 26 hours ago. A source without any success
counts from when it was added. `GET /health/freshness` reports the same to operators. Alert on HTTP errors, an empty array, or any
`overdue: true`. Each entry includes the canonical `source` URL and `last_run`
completion timestamp (null for no success). The API starts no scheduler.
IMAP and trend reports remain manual until separately scheduled.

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
and `GET /signals/{product_id}` cover only sources on the tenant's active watchlists. Stores
entered during setup form that watchlist. The dashboard, product lists and digests use it too.

## Plans and billing

`apps/api/plans.json` defines the plans and their limits (`null` means unlimited). Every tenant
starts on Free, which needs no Stripe configuration.

| Plan | Sources | Team members | Scheduled digests |
|---|---|---|---|
| Free | 3 | 2 | Weekly |
| Pro | 20 | 10 | Daily and weekly |
| Enterprise | Unlimited | Unlimited | Daily and weekly |

A request that would exceed a limit returns 402 with a message naming the upgrade. Tenants already over a limit
keep what they have but cannot add more.

To sell Pro, create a recurring price in Stripe, enable the customer portal, and add a webhook for
`https://<api>/billing/webhook` with the `customer.subscription.created`, `customer.subscription.updated`
and `customer.subscription.deleted` events. Then set `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` and
`STRIPE_PRICE_PRO`. Checkout returns to the web origin it was opened from, which must be in `ALLOWED_ORIGINS`.

Enterprise is assigned by an operator, and Stripe events never change it:
`UPDATE tenants SET plan = 'enterprise' WHERE id = <tenant>`.

## Trend reports

`POST /reports/generate` starts a report in the background and returns its `job_id`.
`GET /reports/{id}` returns the progress, then the report with its evidence, and `GET /reports` lists
past ones. The body `{"depth": "complex"}` uses Claude Opus instead of `AGENT_MODEL`.

The agent queries the tenant's watched sources, newsletters and earlier reports with read-only tools.
It never writes a figure: it names a field of a tool result, and the API fills in the value. A figure it
types itself, or a claim without evidence, is marked `[unverified]`.

| Limit | Value |
|---|---|
| Per run | 12 model calls, 40 tool calls, `AGENT_MAX_TOKENS` and 10 minutes |
| Per tenant | One report at a time. One per seven days on the Free plan, unlimited on others |
| All tenants | `LLM_DAILY_SPEND_CAP_USD`, which also covers enrichment, image tagging and newsletters |

Every Claude call is logged in `llm_calls` with its tokens, estimated cost, tenant and purpose. If the
daily spend cannot be read, Claude calls are blocked. Restricted PostgreSQL roles therefore need these grants,
plus usage of the new ID sequences:

```sql
GRANT SELECT, INSERT, UPDATE ON trend_reports_v2 TO <api_role>;
GRANT SELECT, INSERT, UPDATE, DELETE ON text_embeddings TO <api_role>;
GRANT SELECT, INSERT ON llm_calls TO <api_role>, <collector_role>;
GRANT EXECUTE ON FUNCTION llm_spend_since(timestamptz) TO <api_role>, <collector_role>;
```

## Repo layout

```
apps/
  web/   Next.js frontend
  api/   FastAPI backend, collection CLI and migrations
infra/   (reserved) deploy configs
```

## Push to GitHub

```bash
git remote add origin https://github.com/<you>/pendulum.git
git push -u origin main
```

## Daily and weekly digests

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
out and whose plan includes that digest. The Free plan is weekly only. There is no separate tenant status in this schema. Check the JSON counts
and nonzero exit status for failures. Re-running sends again to successful
recipients. For a non-owner PostgreSQL cron role, grant read access to market
and watchlist data, tenants and users, plus `GRANT EXECUTE ON FUNCTION digest_tenant_ids()
TO digest_cron`. The function lists tenant IDs only. Each tenant's users and
watchlists are read in a separate RLS-scoped session.

Setup in the web app creates the watchlist. Highlights use the union of
active lists and active sources. An empty watchlist stays empty. The daily
summary uses today's complete UTC runs and yesterday's complete runs for
comparisons. First sightings do not imply product launches. Weekly summaries
compare the first and last observations of each source and category across
seven UTC dates, keeping currencies separate.

For a bearer-authenticated preview, call `GET /digest/preview?cadence=daily` or
`GET /digest/preview?cadence=weekly` (default). Members and admins can call
`POST /digest/send-test` with the same query parameter. Tests always go to
the current account, even if scheduled mail is disabled.

## Shopify store connection

Use a custom-distribution Shopify app supporting the authorization code grant and offline access.
Set `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET` and a stable Fernet `ENCRYPTION_KEY`
(see `.env.example`) on the API. Give the sync job the same encryption key. Register
`<PUBLIC_API_URL>/store/callback` and grant `read_products`, `read_orders` and `read_inventory`.
Serve the web app and API on the same site over HTTPS so the browser accepts the
10-minute HttpOnly installation cookie. The first `ALLOWED_ORIGINS` entry receives the return redirect.

Run `alembic upgrade head`. Use PostgreSQL roles without superuser or BYPASSRLS privileges.
Grant the API and sync roles access to the new tables and their sequences. The sync role
also needs EXECUTE on `digest_tenant_ids()` for ID enumeration and SELECT on the market
tables and signal views. Each shop is processed in a separate tenant-scoped transaction.

Open **Shopify store** and enter the permanent myshopify.com domain. Schedule
`python -m cli sync-sales` from `apps/api` after collection. The initial import covers 59 days
within [Shopify’s default order history](https://shopify.dev/docs/api/admin-rest/latest/resources/order).
The requested REST 2024-01 version is retired. Check the actual version Shopify serves under
[API versioning](https://shopify.dev/docs/api/usage/versioning) before deployment.
Subsequent runs import new orders only. Later refunds, edits and cancellations are not reconciled.
Revenue uses line price times quantity less line discount, in shop currency.

Calibration requires complete snapshots collected for the shop or its primary storefront.
It compares variant sellout events per day with units ordered in non-overlapping 14-day
product windows ending on a demand or sellout signal. Intervals use the Fisher transform
and assume independent samples. All results stay private to that tenant. Global publication
is disabled and would require at least five distinct contributing tenants. Disconnecting
revokes the installation and deletes the tenant’s token, imported lines and calibration.
