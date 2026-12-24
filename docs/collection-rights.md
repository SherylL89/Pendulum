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
