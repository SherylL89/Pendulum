# Apparel seasonality preview

Open `/seasonality` for a browser-only Build 8 experiment. All default observations, release dates and revisions are fictional. The three dresses stay fictional after import. No collection, persistence, vision inference, reporting or forecast integration occurs.

The cutoff spans January 1, 2025 through December 24, 2026. Each chart covers the preceding twelve complete calendar months. For each month and its counterpart twelve months earlier, select the latest release dated on or before the cutoff, inclusive at day precision. Version numbers count supplied eligible releases for that month. Missing months stay blank. The headline uses the latest month with both index observations. Try November 4 and 5, 2026 to see the September revision.

The CPIAPPNS reference represents US city average CPI-U apparel, seasonally unadjusted, with 1982–84 set to 100. Compare year-over-year changes as 100 × (current / prior − 1), calculated separately for index points and the arithmetic mean of three fixed US dress prices in USD. Different baskets and independent chart scales limit comparison. This does not establish promotional depth, a verified markdown, demand or predictive performance.

## Optional local CSV

Prepare a UTF-8 comma-delimited file up to 512 KiB with this exact header and metadata. These example rows are synthetic.

```csv
series_id,units,basis,month,release_date,value
CPIAPPNS,1982-84=100,NSA,2025-11,2025-12-12,120.1
CPIAPPNS,1982-84=100,NSA,2026-11,2026-12-12,122.5
CPIAPPNS,1982-84=100,NSA,2026-11,2026-12-18,122.7
```

Supply one positive decimal value per month and publication date, with up to six digits on either side of the decimal point. Publication must follow the observation month. Include each revision with its actual publication date. A two-column date/value download lacks this information. Verify provenance and vintage completeness independently. The preview cannot detect backdated revisions or authenticate the file. Invalid imports preserve the previous dataset. Reset or reload to discard the import.

From `apps/web` run `node --test tests/seasonality.test.mjs` with Node 24.
