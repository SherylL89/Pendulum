import test from "node:test";
import assert from "node:assert/strict";
import {
  compare,
  demo,
  endDate,
  header,
  metadata,
  parseSeries,
  startDate,
} from "../src/app/seasonality/model.ts";

const csv = (...rows) => [header, ...rows.map((row) => metadata + "," + row)].join("\r\n");
const series = parseSeries(
  csv(
    "2026-11,2026-12-20,121",
    "2025-11,2025-12-10,100",
    "2026-11,2026-12-10,110",
    "2025-11,2026-12-21,110",
    "2026-11,2027-01-01,999",
  ),
);

test("cutoff is inclusive for both periods and revisions regardless of input order", () => {
  const last = (day) => compare(series, "2026-12-" + day).at(-1);
  assert.equal(last("09").current, undefined);
  assert.equal(last("09").indexChange, null);
  assert.equal(last("10").current.value, 110);
  assert.equal(last("19").current.count, 1);
  assert.equal(last("20").current.count, 2);
  assert.equal(last("20").indexChange.toFixed(1), "21.0");
  assert.equal(last("21").indexChange.toFixed(1), "10.0");
  assert.equal(last("24").current.value, 121);
  assert.deepEqual(compare(series, endDate), compare(series.slice(0, -1), endDate));
});

test("no interpolation or substitution of adjacent months, no CPI effects on prices", () => {
  const sparse = compare(
    parseSeries(csv("2026-11,2026-12-10,100", "2025-10,2025-11-10,90")),
    endDate,
  );
  assert.equal(sparse.at(-1).indexChange, null);
  assert.equal(sparse.at(-2).current, undefined);
  const prices = (rows) =>
    rows.map(({ price, priorPrice, priceChange }) => [price, priorPrice, priceChange]);
  assert.deepEqual(prices(sparse), prices(compare(demo, endDate)));
});

test("fixture rolls across years and excludes incomplete months and invalid dates", () => {
  const rows = compare(demo, startDate);
  assert.equal(rows.length, 12);
  assert.equal(rows[0].month, "2024-01");
  assert.equal(rows.at(-1).month, "2024-12");
  assert.equal(rows.at(-1).current, undefined);
  assert.ok(compare(demo, endDate).every((row) => row.indexChange !== null));
  for (const date of ["", "2026-02-29", "2024-12-31", "2026-12-25"])
    assert.deepEqual(compare(demo, date), []);
});

test("reject malformed, mixed or ambiguous releases as a whole", () => {
  const row = "2026-01,2026-02-12,122.4";
  const valid = csv(row);
  for (const input of [
    header,
    csv(row, row),
    valid.replace("NSA", "SA"),
    valid.replace("CPIAPPNS", "OTHER"),
    valid.replace("1982-84", "2000"),
    valid.replace("release_date", "date"),
    valid + ",extra",
    ...["0", "-1", "NaN", "1e10", ""].map((v) => valid.replace("122.4", v)),
    ...["2026-02-29", "2026-01-31", "2025-12-01"].map((v) => valid.replace("2026-02-12", v)),
  ]) {
    assert.throws(() => parseSeries(input), undefined, input);
  }
});
