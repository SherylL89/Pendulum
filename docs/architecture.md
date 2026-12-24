# Pendulum Architecture

Updated: Build 1B · December 2026

---

## System overview

```
Browser (Next.js / Vercel)
   │
   │  HTTPS + JWT
   ▼
FastAPI (apps/api · Render)
   │
   ├─ SQLAlchemy ORM
   │
   ▼
PostgreSQL (Supabase)
   │
   ├── sources          (one row per tracked store)
   ├── source_runs      (one row per source per UTC day)
   ├── variant_snapshots (daily prices, availability)
   ├── tenants / watchlists / watchlist_sources
   └── raw_feed_archive  (gzip'd Shopify JSON for each fetch)

External cron (Render cron job → `python -m cli collect`)
   │
   └─ scraper.snapshot() → per-source: fetch, archive, store
      └─ enrich.run()   → taxonomy enrichment for new products
```

---

## Processes

| Process | Host | Trigger | Key module |
|---|---|---|---|
| API server | Render (web service) | On request | `main.py` |
| Daily collection | Render cron | Recommended: 06:00 UTC daily (actual setting unverified) | `cli.py collect` → `scraper.snapshot()` |
| Freshness watchdog | Render cron | Recommended: hourly (actual setting unverified) | `cli.py freshness` |
| Manual full refresh | API background task | User click | `manual_refresh.start()` |
| Single-store retry | API background task | User click | `manual_refresh.start_source_retry()` |
| Enrichment | Inline after collect | After every run | `enrich.run()` |
| Discovery | Optional cron | Schedule unverified | `cli.py discover` |

---

## Collection flow (Build 1B)

```
Cron: cli.py collect
  └─ scraper.snapshot()
       ├─ For each active Shopify source (SCRAPE_SOURCES + DB registered)
       │    ├─ _ensure_source() — create on first sight
       │    ├─ fetch_feed()     — robots.txt check, then page-by-page
       │    ├─ _archive()       — raw pages → raw_feed_archive
       │    └─ _store()         — upsert products, variants, snapshots, source_run
       │         └─ record_attempt() — track consecutive_failures, last_success
       └─ enrich.run()          — categorize un-enriched products
```

### Manual refresh (full watchlist)

```
POST /watchlists/refresh
  └─ manual_refresh.start()
       ├─ Check _capacity semaphore (1 slot)
       ├─ Save job state to Tenant.watchlist_refresh
       └─ BackgroundTask: _run(tenant_id, source_ids)
            ├─ scraper._collect() per source (also updates _running_sources)
            └─ Save final status to Tenant.watchlist_refresh
```

### Single-store retry (Build 1B)

```
POST /watchlists/refresh/{source_id}
  └─ manual_refresh.start_source_retry()
       ├─ Check _running_sources (shared with full refresh)
       ├─ Save retry state to Tenant.watchlist_refresh["retries"][source_id]
       └─ BackgroundTask: _run_single(tenant_id, source_id, url)
            ├─ scraper._collect()
            ├─ _classify_error() → error_kind
            └─ Save result to Tenant.watchlist_refresh["retries"][source_id]

GET /watchlists/refresh/{source_id}
  └─ Returns retry state + last SourceRun summary
```

---

## Error classification

Failure reasons are classified from `SourceRun.error_message` at query time.

| `error_kind` | Trigger | UI guidance |
|---|---|---|
| `access_denied` | HTTP 403, robots.txt disallow, `ForbiddenAddress` | Use an authorized feed or contact the store. |
| `partial_catalog` | 25,000-item cap (100 pages with no empty page) | Known Shopify limit. Partial data is preserved. |
| `transient` | HTTP 429/5xx, `ConnectionError`, timeout | Retry may succeed. Automatic retry on next cron. |
| `empty_feed` | Feed returned no products | Check if the store is active. |
| `unknown` | Anything else | Investigate error message. |

---

## Freshness monitoring

`freshness.source_freshness()` returns per-source:

| Field | Description |
|---|---|
| `overdue` | No complete successful run in the last 26 hours |
| `consecutive_misses` | Skipped or unsuccessful days since the last success, capped at 28 days. Excludes today before its first attempt. |
| `runs_last_28d` | Complete successful runs in the trailing 28-day window |

The reliability target is 27 of 28 days. The watchdog checks the 26-hour limit independently. `cli.py freshness` exits non-zero when any source is overdue. Cron monitoring infrastructure (PagerDuty, Render alerts) should treat non-zero exit as an alert.

---

## Tenant boundaries

- `Tenant` — one row per customer workspace
- `Watchlist` / `WatchlistSource` — private to the tenant, links to shared `Source` rows
- `Tenant.watchlist_refresh` — JSON column storing the full-watchlist job state and per-source retry states; keyed by `retries[source_id]`
- `SourceRun`, `VariantSnapshot` — shared market data; never tenant-scoped
- API sessions set `tenant_id` via `SessionLocal(tenant_id=…)` for row-level scoping

---

## Pricing rule (shared, Build 1A)

The eligible offer rule is defined once and shared across Dashboard, Markdown Intelligence, Style Matches, Compare and reports:
- **Available** variants only (Shopify `available = true`)
- **Positively priced** (price > 0)
- **Known currency** (currency ≠ `XXX`)
- Use the lowest eligible current price and identify the variant separately from the largest eligible discount. See `pricing.py` and `catalog.py`. The current benchmark excludes collections older than 26 hours. Historical records remain available.
- Set `PENDULUM_SOURCE_MARKETS` only for verified selling markets. A percentage gap needs the same known market and currency. Unmapped stores retain separately labeled prices.

### Report lineage

The API scopes watchlists by tenant. Catalog and markdown queries join complete runs to variant snapshots. Agent tools query dated offers and tenant content. The trend agent records the evidence behind generated reports, with rule-based output available without a model. Historical reports can describe older snapshots. Never treat an absence of comparison prices as evidence of a full-price strategy.

---

## Deployment settings (current intent)

| Setting | Value |
|---|---|
| API host | Render web service (auto-deploy from `main` branch) |
| Database | Supabase PostgreSQL (connection pooling via SQLAlchemy) |
| Frontend | Vercel (auto-deploy from `main` branch) |
| Demo seeding | Verify `SEED_ON_START` is unset or 0 on Render |
| Allowed CORS origins | Set via `ALLOWED_ORIGINS` env var; must not include `*` in production |
| Operator tenant | `OPERATOR_TENANT_ID` env var; unlocks health/discovery tools |

Schema migrations are managed by Alembic. Never call `Base.metadata.create_all()` in production.

---

## Operations verification checklist (Build 1B)

Run before each release:

### Collection health
- [ ] `cli.py freshness` exits 0 when all active sources have a run within 26 hours
- [ ] `cli.py freshness` exits 1 when any active source is overdue; check JSON output for `overdue: true`
- [ ] `cli.py collect` exits 0 when all sources complete; exits 1 on any failure or partial
- [ ] After a collect run, `GET /health/freshness` returns `overdue: false` for all sources

### Watchlist health display
- [ ] A source with a 403 error shows `error_kind: access_denied` and the "blocks automated tracking" message
- [ ] A source that hit the 25,000-item Shopify cap shows `error_kind: partial_catalog` with page and product counts
- [ ] A transient failure shows `error_kind: transient` with a "Retry may succeed" prompt
- [ ] `consecutive_failures` increments correctly; source transitions to `blocked` after 7 failures

### Single-store retry
- [ ] `POST /watchlists/refresh/{source_id}` starts a retry for a failed store
- [ ] Retry returns `status: running` immediately; polls to `success`, `partial`, or `failed`
- [ ] A second POST while running returns the same running job (no duplicate launch)
- [ ] A retry within 60 s of a completed one returns HTTP 429
- [ ] A retry of a source currently in a full-refresh collection returns HTTP 503
- [ ] A tenant cannot retry a source it does not watch (HTTP 404)
- [ ] MESHKI (HTTP 403) retry returns `status: failed`, `error_kind: access_denied`, `products: 0`

### Coordination
- [ ] Full refresh (`POST /watchlists/refresh`) and single-store retry do not run the same source concurrently
- [ ] Completing a single-store retry updates the watchlist health (re-fetch shows new run)
- [ ] After a successful single-store retry, `GET /watchlists` reflects the new `last_success` and `overdue: false`

### Freshness tracking (28-day window)
- [ ] After 27 consecutive successful daily runs, `runs_last_28d >= 27` and `consecutive_misses == 0`
- [ ] A simulated missed-job (no run for 26+ hours) is flagged `overdue: true` within one hourly freshness check
- [ ] Two sources with separate complete dates both appear in `GET /health/freshness` with correct `runs_last_28d`

---

## Decision log

| Date | Decision | Reason |
|---|---|---|
| Dec 2026 | One SourceRun row per source per UTC day; a better retry updates it | Keeps history queryable without a separate retries table |
| Dec 2026 | Error kind classified at query time from error_message string | Avoids a schema migration while keeping the API stable |
| Dec 2026 | Per-source retry state stored inside `Tenant.watchlist_refresh["retries"]` | Reuses the existing JSON column; avoids a migration |
| Dec 2026 | `_running_sources` in-memory set shared between full refresh and single retry | Prevents same-source concurrent collection within one API process; a PostgreSQL transaction advisory lock also coordinates manual and cron fetches across processes |
| Dec 2026 | `consecutive_failures >= 7` auto-blocks a source | Stops hammering access-denied stores; operator can re-enable |
| Dec 2026 | currency defaults to `XXX` (ISO "no currency") not USD | Explicit: never guess currency; keeps comparisons valid |
