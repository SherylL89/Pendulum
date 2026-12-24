# Collection permissions · Build 12

## Operator policy

A successful response cannot establish a right to collect, archive, redistribute or train a model. Record the contract, scope, jurisdiction, reviewer, permitted fields, retention, expiry, opt-out instructions and evidence outside the application. Only operators should configure grants. References must be opaque IDs without credentials or personal details.

| Setting for PENDULUM_COLLECTION_GRANTS | Behavior |
|---|---|
| Unset | Compatibility mode. Existing and newly submitted Shopify URLs outside the review list can be probed and collected without documented approval. JSON-LD stays off. |
| `{}` | Hold all covered store collection, including discovery. Recommended starting point for commercial staging. |
| Object keyed by exact URLs | Only matching, unexpired grants work. Unrecognized, blank or malformed settings hold collection. |

Set the same variable independently in **every** API and collection worker, including CLI jobs. Restart processes to change it. Environment removal restores compatibility mode. Verify the setting after deployment and before enabling any worker. An empty object will pause all Shopify watchlist collection. This is a start-of-request check. Stop active jobs separately for urgent revocation.

The six domain families in `collection_policy.HOLDS` always take precedence, including subdomains. Review the relevant market and agreement before changing that list in code. These checks do not identify other domains owned by the same business. Holds preserve watchlist membership and earlier history. They do not remove cached reports or stop display of data already imported. Handle offboarding, takedowns, historical eligibility and AI use separately.

Example configuration using fictional sources only

```json
{
  "https://retailer.test": {
    "method": "shopify", "reference": "EXAMPLE-1", "through": "2027-01-31",
    "automated_access": true, "commercial_analysis": true, "raw_archive": true,
    "history": true, "shared_catalog": true, "customer_display": true
  },
  "https://brand.test/products/example": {
    "method": "jsonld", "reference": "EXAMPLE-2", "through": "2027-01-31",
    "automated_access": true, "commercial_analysis": true
  }
}
```

Shopify grants cover the canonical store or collection (no trailing slash or products.json), root robots and metadata requests, discovery and paginated product feed. Confirm rights for all stored and displayed fields, including product imagery. A limited single-merchant license cannot authorize the shared pipeline. JSON-LD grants cover one HTTPS product page and its origin's robots file. Dates are inclusive in UTC. These examples grant no rights.

## Structured data pilot

From apps/api, run `python -m catalog_pilot https://brand.test/products/example` after replacing the example with an approved URL. This is an operator CLI, with no public endpoint. It checks approval before DNS, validates public addresses, pins the destination, uses the Pendulum user agent, honors robots rules and crawl delay, refuses redirects and does not retry. It caps each response at 2 MB. Audit the operator's handling of stdout, which may include approved facts.

The parser supports Product, ProductGroup variants and @graph with a single explicit USD Offer, SKU and in/out stock. It does not infer market, completeness, demand, first markdown or historical trends. Exit 1 means collection stopped. Exit 2 flags data quality issues such as duplicates, malformed data and ambiguous offers. Exit 0 means the narrow checks passed. Every output stays incomplete. No link expansion, model calls, persistent writes or report integration. Use an independently authorized full reference for coverage testing.

Watchlist collection separately rejects redirects during feed retrieval, checks each pagination URL against robots rules and stops when robots is inaccessible except for 404/410. Discovery may validate a www alias after a fresh policy and robots check. Confirm canonical URLs when migrating stores.

## Release gates

1. Stage with an empty grant object, then a single reviewed source. Exercise unknown, expired and held hosts before adding any further grants.
2. Verify that mixed refreshes omit held stores, held-only refreshes explain the pause and no attempt affects historical counts. Investigate redirects before granting the canonical origin.
3. Implement retention, deletion, display and downstream export controls before production commercial rollout. This module only governs new storefront collection. It does not govern merchant OAuth, uploaded files, newsletter ingestion or AI.
4. Monitor grant expiry, collection failures, missing fields and price agreement. Require a separate, tenant-scoped importer for restricted supplier feeds. No live retailer data or permissions are bundled.

Run `python -m pytest -q tests/test_collection_policy.py tests/test_tenancy.py tests/test_scraper.py tests/test_discovery.py` with TEST_DATABASE_URL unset for local SQLite tests.

## Builds 12C–E · private batch pilot

Run this CLI separately from the API. Only use synthetic fixtures or data covered by documented permissions. Never set the live API's grant variable to enable an isolated pilot. There is no background job. Source rights, US scope, reference independence, retention and permission for local exports require human confirmation.

From apps/api, test the local feed path in a temporary working directory with this synthetic example.

```sh
work=$(mktemp -d)
printf '%s\n' 'item_group_id,id,price,availability' 'D12,D12-S,90.00 USD,in_stock' > "$work/reference.csv"
printf '%s\n' 'Style,SizeSKU,USDPrice,State' 'D12,D12-S,90 USD,in_stock' > "$work/feed.csv"
cat > "$work/profile.json" <<'JSON'
{
  "retailer": "SyntheticStore", "market": "US", "date": "2026-01-01",
  "reference_id": "fixture-1", "through": "2099-01-01",
  "analysis_authorized": true, "local_export_authorized": true,
  "columns": {"item_group_id":"Style","id":"SizeSKU","price":"USDPrice","availability":"State"}
}
JSON
python -m catalog_batch "$work/profile.json" --reference "$work/reference.csv" --supplier "$work/feed.csv" --output "$work/sample.csv"
```

Each retailer profile can map four distinct supplier fields. Exclude personal information and all extra columns. Require a stable product ID, variant SKU, unconditional price with USD suffix and explicit in_stock or out_of_stock. The independent reference uses the four canonical headers shown above. Files are UTF-8 with up to 10,000 rows and 2 MB. Operator fields in the profile describe a review decision, not a contract or an automatic rights check.

For a web pilot, omit --supplier and set the observation date to the current UTC date. Add a pages object to the profile mapping each exact product URL to one stable product ID. Use only single-product pages and their own variants. Recommendations or unrelated product markup can contaminate the sample. Each URL needs its own current JSON-LD grant in the operator process. Verify that permission covers the batch frequency and output use. All URLs are checked before making a request. The CLI processes at most 100 pages on one origin sequentially, with one robots check, shared pacing and no retry. A blocked request stops the run. A product page never establishes full catalog coverage.

The JSON report gives variant coverage against the reference, exact price agreement on matched keys and issue counts. The 95% and 98% thresholds are pilot indicators only. Any issue blocks export, even if the percentages pass. Exit 0 means clean, 2 means review or invalid arguments and 1 indicates a stopped operation. A clean file written with --output is private and cannot replace a previous file. Remove it on schedule. The report always marks catalog completeness false. No database imports, dashboards or sellout inferences result.

Triage defaults to local suggestions. Only --ai plus external_triage_authorized set to true can request a model call, subject to the existing API key, spend cap and cost logging. The model receives predefined diagnostic codes and counts. It can only change their priority, with invalid output falling back to local rules. No URLs, merchant names, product fields, raw markup, generated code or automatic fixes. Review any proposed action independently.
