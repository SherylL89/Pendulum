# Retailer feed preview

Open `/feeds` to inspect a synthetic example or choose an authorized local CSV. The sample has seven records, four flagged rows, one extra duplicate and one missing day. Reset to demo clears the local preview, mapping, filters and rights checklist. The feature makes no network requests and writes no browser or server storage.

Use UTF-8 comma-separated input with unique headers, at most 2,000,000 bytes, 10,000 records, 60 columns and 512 characters per cell. Blank lines are ignored. Record numbers count the header as 1 and quoted multiline fields as one record. The preview shows 20 records per page. Counts cover the entire file.

```csv
retailer,market,product_id,variant_id,date,price,currency,availability,list_price,size
Fern Studio,US,D12,D12-S,2026-12-01,89,USD,in stock,110,S
```

Map columns manually if the suggested headers differ. List price and size are optional. IDs are trimmed, case-sensitive strings. Market and currency are uppercased and checked against browser region and currency data. Confirm actual selling markets, local currency and variant stability separately. Dates are daily YYYY-MM-DD values. Prices must be positive decimals with at most four fractional digits. See Accepted values on the page for stock labels.

Field counts measure presence. Duplicate keys and internal gaps use structurally aligned records with a retailer, recognized market, product ID, variant ID and valid date, even if other fields fail. Multiple observations on the same date count as one sighting. No dates are inferred outside each identity’s first and last sightings. A single sighting cannot establish continuity.

Before a pilot, document supplier rights, cost, history and refresh lag. Check category coverage against an independent catalog denominator (target ≥95%) and exact price agreement against matched observations (target ≥98%). The preview cannot verify either target or authorize publication.

## Offline tests

From `apps/web` with dependencies installed, run

```sh
out=$(mktemp -d)
node_modules/.bin/tsc --target es2017 --lib dom,esnext --strict --skipLibCheck --module commonjs --esModuleInterop --jsx react-jsx --outDir "$out" src/app/feeds/*.ts*
NODE_PATH="$PWD/node_modules" node --test "$out/feed.test.js"
```

## Starter and monitoring

Choose **Explore 28 synthetic days** to load 8,960 observations for 320 variants from five fictional stores. The 28 dates cover 1–28 November 2026. Download demo CSV always returns the original synthetic rows. Reset restores the original seven-row quality example. The data stays in the browser.

Observed price cuts count variant transitions across consecutive UTC dates for identical retailer, market, product, variant and currency keys. Both observations must be valid, unique and in stock. The chart shows up to 28 dates containing valid in-stock records. Multiple variants can represent one product. A missing observation cannot establish a sale. A reference-price discount alone cannot establish a price cut.

The [operator pilot](collection-rights.md) can export clean single-day files for local preview. No customer files or demo observations are added to the shared catalog.
