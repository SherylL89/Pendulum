# Pendulum Architecture

Updated for Builds 4, 5, 6A, 7A, 8A and 9A · December 2026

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
| Daily collection | Render cron | Inactive. Use Watchlists → Refresh data daily. Blueprint specifies 06:00 UTC | `cli.py collect` → `scraper.snapshot()` |
| Freshness watchdog | Render cron | Inactive. Blueprint specifies minute 15 each hour | `cli.py freshness` |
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
| `transient` | HTTP 429/5xx, `ConnectionError`, timeout | Retry may succeed. Retry on the next manual refresh while cron is inactive. |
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

## Build 2 · Style matches

The picker at `GET /matches/search` still pages by product ID. For `GET /matches/{product_id}`, `after` now counts ranked results to skip. Start at zero and use the returned `next` offset until it is null. The web client carries the offset through Compare and back. Ordering is deterministic for an unchanged catalog. A refresh can move results between pages, so restart at zero to review a changed catalog.

Each request checks the anchor and competitors against the tenant’s active watchlists, active stores and latest complete run within 26 hours. Other products at the anchor’s store are excluded. At least one in-stock positive offer in a recognized currency is required. An explicit matching market and currency are required for a price gap. The displayed starting price and largest advertised discount can have different supporting variants. A missing comparison price leaves the promotion status unknown.

The query uses the existing source, variant and run indexes. A substring filter on garment aliases and potential shared features includes synonyms and normalized fields. SQL streams candidates in batches of 512. A per-process cache of up to 32,768 profiles uses every classification input as its key. Changes to text or enrichment automatically select a new key. Stock, prices, runs, tenant membership and rankings are queried afresh. There is no persisted attribute index or migration. Filtering still scans text, and ranking holds the qualifying results in memory.

The existing Shopify and Fashionpedia rules require the same garment and a shared feature beyond color or audience. Conflicting structural attributes or audiences disqualify a pair. Two or more substantive agreements with no known disagreements qualify as a comparable style. Other positive scores are weak alternatives. Within each group, substantive agreements earn two points, shared color earns one and each difference costs one. Product ID breaks ties. The API sorts before taking 12 rows, then loads their offer evidence. No cross-store identity is inferred from a title, image or store-local ID.

### Reproduce the local measurement

From `apps/api`, run `python benchmark_matches.py` with the API dependencies installed and commit `b649e65` available locally. The script creates 20,273 synthetic one-size listings at 14 stores in memory, with mixed garment types and some sold-out variants. It times the Python route including SQL and evidence retrieval, excluding HTTP and serialization. The baseline imports the matching and classification files from that commit with the current shared helpers. Each cold result is the first call, followed by ten calls for the warm median.

| Local SQLite run | Cold | Warm median | Candidates scored | First product ID |
|---|---:|---:|---:|---:|
| Previous first window | 113.0 ms | 103.5 ms | 600 | 8 |
| Global ranking | 349.4 ms | 145.1 ms | 4,770 | 20,273 |

The global result took 41.6 ms longer at the warm median and found the planted best hit. This fixture measures retrieval and ordering only. A separate local PostgreSQL run on the same synthetic catalog returned ID 20,273 first after checking 4,770 candidates. The first request took 233.4 ms and the median of five subsequent requests was 87.6 ms. Hosted PostgreSQL latency and a representative blind evaluation remain open. Record top-five precision, misses, coverage and recall against Shopify taxonomy alone before claiming the 90% precision and five-point recall improvement targets.

## Build 3 · Weekly buyer brief

Reports loads `GET /reports/buyer-brief` as a read-only, deterministic query. The separate trend report button still uses the existing queued generation route and its quotas. Opening or refreshing the brief creates no job, calls no model, sends no email and writes no report. It uses active watchlist membership from the authenticated tenant. It never expands an account's source entitlement.

The default `panel=pilot` matches the exact storefront hosts dissh.com, aninebing.com, staud.clothing, veronicabeard.com and thefrankieshop.com, with or without www. These names identify candidates only. A US market entry in `PENDULUM_SOURCE_MARKETS` for the exact canonical URL and USD pricing are required. Missing stores, unverifiable markets and inactive, incomplete or stale sources are surfaced separately. The `watched` panel evaluates all watched sources under the same rules.

### Evidence and ranking

- The cutoff is the latest successful complete run for each store completed by the evaluation time, at most 26 hours old. A variant must be available and positively priced at every step. Missing days, partial runs, missing listings and unavailable or invalid observations break the path.
- Eight consecutive UTC dates establish a seven-day comparison. A shorter uninterrupted suffix of two through seven observations supports only a shorter change. One date alone never supports a recommendation. The same variant ID must support both prices. Size, color, SKU and URL come from current catalog metadata. Historical labels, logged-out shipping to ZIP 10001, offer terms and public eligibility cannot be independently verified by these snapshots.
- Rank actual net price declines by weekly evidence first, then percentage decrease, longer interval, product ID and variant ID. Keep one winning variant per product. An advertised comparison price alone never qualifies. The five-card limit is applied after ranking across the entire panel. Per-store counts and the omitted count expose truncation. This query bypasses the legacy agent's 25-row and 60-point limits.
- Each card links to product history and style matches and includes a storefront link when a handle exists. Run and snapshot IDs identify the underlying prices, availability and dates. The endpoint reads selected paths again before publication and suppresses recommendations if evidence has changed. A refresh recomputes the brief. No weekly drops among covered variants means no action on that evidence. Absence of comparable data is explicitly inconclusive.

### Local sandbox

From `apps/api`, run `python sandbox_brief.py > /tmp/brief-replay.jsonl`. The standalone process clears inherited settings, sets the model spend cap to zero, denies outbound socket requests and migrates a disposable in-memory SQLite database for each seed. Each JSON line includes the frozen event ledger, fixture script checksum, runtime versions and timed responses with evidence IDs. The replay inserts synthetic observations directly. It exercises watchlist mutations against preloaded sources, including duplicates, source 21 and membership-limit policy. No subscriptions or provider calls are needed.

The local run used Python 3.14.3 and SQLAlchemy 2.0.59. Seeds 42, 43 and 44 rotated price cuts across 50 synthetic stores in five blocks. Each store carried 100 styles in two colors and four sizes for 56 daily dates, or 2,240,000 observations per seed. Four arms ran at days 1, 2, 7, 14, 21, 28, 35, 42, 49 and 56. Evaluation excluded future dates. Times below cover the query and assembly, excluding HTTP, setup and serialization.

| Arm | Calls | Median ms | p95 ms |
|---|---:|---:|---:|
| Pro 5 | 30 | 136 | 150 |
| Pro 20 | 30 | 613 | 689 |
| Enterprise 20 | 30 | 603 | 647 |
| Enterprise 50 | 30 | 1,481 | 1,696 |

Matched 20-store responses agreed at all 30 checkpoints. Pro rejected source 21 with HTTP 402 and Enterprise accepted it. In each final 50-store replay the winning 60% cut came from store 48, 49 or 50. Ten products fell, five appeared and five were explicitly omitted. API regressions separately cover the pilot, stock substitutions, comparison-price-only changes, partial days, stale observations, tenant isolation, evidence mutation and a 30th-row winner.

These are synthetic feasibility results. They do not establish Enterprise buyer value or hosted throughput. PostgreSQL replay, real pilot coverage, partner and campaign data, manual blind scoring, broader event-class controls, timed worksheet comparisons and AI quality remain unverified. The goals of at least 90% precision in the top five, 80% eligible-event recall and a 25% improvement in median decision time have not been measured. The ten-point expansion recall gate and shared-panel precision safeguard remain open.

## Assortment and lifecycle

The Assortment page queries `GET /assortment` using active watchlist membership. Each retailer product counts as one style. Color names are normalized within each style and sizes are counted as variants. The latest complete date anchors the current selection. Share changes use stores present on both comparison dates. The baseline date maximizes matched stores within the requested period and favors the longer interval on ties. Price summaries require fresh offers and a verified market and currency.

The query examines up to 90 days of observations with 28 additional days for baseline checks. A new style needs 28 complete prior dates and a second sighting. Missing listings may return. Neither first observation nor disappearance proves a launch or discontinuation. A gap or change of tracked variant ends price follow-up. Time to first cut is measured among observed cuts, with incomplete follow-up reported separately.

## Campaign calendar and inbox

Newsletters loads `/campaigns` and `/campaigns/{message_id}` from the tenant's stored messages. Reminder grouping uses a seven-day window. A price coincidence requires an exact, unique product link and comparable consecutive variant prices near receipt. It cannot establish promotion impact or sales.

The [inbox guide](newsletter-inbox.md) covers administrator connection tests and manual polling. Migration 0014 stores per-tenant receipt identities alongside newsletter writes for safe retries. IMAP settings stay on the server. Mailbox provisioning, subscriptions, live verification and scheduled polling are separate operational work.

## Attribute markdowns

The Markdowns page uses `/attribute-markdowns` and its product drilldown to classify eligible products with the same vocabulary as Style matches. Discount shares include all eligible group members. Average discount includes only discounted items. A median requires one currency and, for multiple stores, a single verified market. Classification coverage and missing comparison prices remain visible.

## Local previews and forecasting

The signed-in web app processes [retailer feeds](retailer-feeds.md) and [review sentiment](sentiment.md) in browser memory. Neither preview publishes imported rows to the catalog. Supplier rights and merchant authorization require independent verification.

The [forecast sandbox](forecast.md) runs entirely on synthetic data. Changing promotion or receipt assumptions recalculates a scenario in the browser. No live sales data, inventory updates or purchase orders are involved.

The [seasonality preview](seasonality.md) compares separate year-over-year changes for an apparel index and a fictional dress panel. Browser-local imports replace only the index. The release cutoff excludes later revisions using the supplied publication dates. Source authenticity and missing revisions remain unverified.

## Decision log

| Date | Decision | Reason |
|---|---|---|
| Dec 2026 | One SourceRun row per source per UTC day; a better retry updates it | Keeps history queryable without a separate retries table |
| Dec 2026 | Error kind classified at query time from error_message string | Avoids a schema migration while keeping the API stable |
| Dec 2026 | Per-source retry state stored inside `Tenant.watchlist_refresh["retries"]` | Reuses the existing JSON column; avoids a migration |
| Dec 2026 | `_running_sources` in-memory set shared between full refresh and single retry | Prevents same-source concurrent collection within one API process; a PostgreSQL transaction advisory lock also coordinates manual and cron fetches across processes |
| Dec 2026 | `consecutive_failures >= 7` auto-blocks a source | Stops hammering access-denied stores; operator can re-enable |
| Dec 2026 | currency defaults to `XXX` (ISO "no currency") not USD | Explicit: never guess currency; keeps comparisons valid |

### Build 10 · Daily buyer workflow

The signed-in shell shares route labels and breadcrumbs in `apps/web/src/components/navigation.ts`. A desktop rail becomes a modal menu below 1024px. Escape closes the dialog and restores focus. Navigation or crossing the desktop breakpoint closes it too. Public authentication and onboarding routes bypass the shell. Calibration depends on the store connection.

Watchlists shows the last successful collection separately from the latest attempt. A full refresh updates the daily snapshot and a retry targets one store. Viewers can inspect progress. The weekly buyer brief reads saved observations. When no watched stores belong to the pilot but others are available, Reports selects all watched stores initially and respects subsequent manual choices. Refreshing the brief, collecting prices and generating a quota-limited report are separate actions.

Dashboard uses the selected period from `/dashboard?days=…`. The API ranks up to eight changes by absolute magnitude. Show the signed change and its baseline date. A listing's starting price can refer to a different variant, so reconstructing a prior price from that amount and a rounded percentage is unreliable. Advertised discounts require at least one eligible comparison price. A null new-item count means the baseline is missing.

Refresh progress remains mounted during period changes and data reloads. The dashboard directs incomplete runs to Watchlists. Build 10 used a synthetic local API and browser checks at 320, 390, 768 and 1280 pixels, with simulated refresh responses for partial completion and single-store retry.

### Build 11 · Assortment and Markdown Intelligence

Both pages prioritize a small summary request. The browser starts the default report as soon as the summary settles or after 450 ms, whichever comes first. Detail takes precedence if it arrives first. Assortment counts products, known categories and variants on the most recent shared date, with colors available at detail time. Markdown Intelligence uses each store’s latest complete collection and applies price eligibility checks. Attributes and the product list load separately.

Run Alembic through `0015_report_cache` before starting the API. Three deferred JSON columns on the tenant row hold shared counts, the initial 25 rows and breakdowns for the 28-day category view, and the 30-day markdown summary. Manual refresh and successful single-store retries prepare results for that tenant. CLI and admin collection use the existing tenant enumeration function. Preparation adds work at the end of collection. If it fails, the next request computes missing results on demand. This also handles the first visit after migration. No additional scheduled service is required.

Reads check active watched sources, successful run identifiers, completion times and counts, market, currency, price freshness and product metadata aggregates. Writes check the key again. Filters bypass the saved default reports. Assortment can reuse classified rows within a process for different filters and pages, up to 24 entries and 26,000 style/color units combined. For manual edits that leave all version fields unchanged, run a fresh collection. Bump the key version in `report_cache._panel` when changing report semantics.

For diagnostics compare the browser measures `pendulum:assortment:first-totals` and `pendulum:markdowns:first-totals` (mount to summary state update) with API `Server-Timing`, `X-Report-Cache` and the `report_request` and `report_cache` logs. Measure cold and warm loads separately. A hit still authenticates and checks the source panel. The API marks responses private and disables browser caching.

The collector retains one successful snapshot per store per UTC date. A complete rerun replaces only the same date. A worse retry preserves the existing complete run. The Assortment view reads up to 90 days of sightings and 28 additional days for baseline checks.

### Build 12 · Source permissions

See [collection permissions](collection-rights.md) for the discovery and refresh checks, staged rollout and isolated structured-data pilot. Existing shared catalog history remains separate from collection eligibility.

Builds 12C–E add an operator-only [batch collector, reconciliation and optional triage](collection-rights.md) plus a [browser-only starter dataset](retailer-feeds.md). Both paths stay outside live analytics.
