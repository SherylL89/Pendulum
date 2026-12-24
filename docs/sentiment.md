# Review sentiment preview

At `/sentiment`, choose a source and try synthetic reviews or confirm permission and choose a local CSV. Each selection replaces the previous preview. Clear preview resets permission, invalidates pending reads and drops the summary. Product IDs stay unverified because the preview has no catalog access.

## Data boundary

Use one consenting merchant, one category and public product reviews only. Remove personal information, private feedback and competitor data before selecting the file. The signed-in user and tenant key the component. Every recognized tenant or workspace ID must match the active tenant, including on excluded rows. Unmarked exports depend on the user's authorization and preparation. Recognized visibility flags exclude restricted or ambiguous rows. Unknown columns are ignored. No parser can establish permission from an arbitrary CSV.

The file and temporary deduplication keys are processed in browser memory. The input resets immediately. React receives counts, normalized date bounds, fixed field names and a selected format label. No filename, free text, arbitrary metadata or identifier is displayed or retained in the summary. Contact pattern filtering is best effort. Clearing the preview does not erase the original file or guarantee immediate browser memory reclamation. The feature adds no requests, logging, exports, storage or database writes. Normal app authentication still applies.

## Supported files

Use UTF-8 comma-separated CSV up to 2 MiB, 100 columns and 5,000 data rows. Use unique headings. Capitalization, spaces and underscores are normalized. The same alias list applies to all three source labels. The first matching alias wins. Examples are synthetic mappings, with no guarantee of support for every vendor export version.

- Generic headings include `review_id,product_id,variant_id,date,rating,text,language,source`.
- Judge.me examples use `body`, `review_date` and `hidden`.
- Yotpo examples use `Review Content`, `Review Score`, `Review Type` and `Published`.

A text column is required. Missing product references, site reviews, empty or oversized texts and explicitly non-English reviews are excluded. Blank language assumes English. Dates use the YYYY-MM-DD prefix. Undated reviews count toward mentions. Repeated IDs and normalized same-day text copies are counted once. Undated text matches require the same product. This can merge independent comments and miss edited copies.

## Interpretation and checks

Review shares use all included reviews. Small fit uses fit mentions, including mixed and unknown, as its denominator. Ratings do not determine labels. Return mentions cannot establish actual returns, reasons or unit rates. No rankings are produced. English keyword rules can miss negation, misattribute sentiment and overlook implicit topics. Separate returns, exchange and survey datasets are outside this preview.

Run offline in `apps/web` with Node 24 and installed dependencies.

```sh
node --test tests/sentiment.test.mjs
node_modules/.bin/tsc --noEmit --incremental false
```

Before live use, test authorized export variants, catalog matching, clearing and account changes in the integrated browser. Independently label 200 permitted reviews across ratings and brands, hold out products, resolve ambiguous cases and report precision, recall and sample counts by topic. The proposed publication threshold is 85% precision per topic. Synthetic fixtures do not validate accuracy.
