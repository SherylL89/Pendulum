import test from "node:test";
import assert from "node:assert/strict";
import { inspectFeed, parseFeed, sample } from "./feed";

const header = "store,country,product_id,sku,date,price,currency,available";
const row = "Fern,US,P,V,2024-02-28,12.00,USD,true";
const check = (...rows: string[]) => inspectFeed(parseFeed([header, ...rows].join("\n")));

test("synthetic example distinguishes gaps, missing cells and duplicates", () => {
  const report = inspectFeed(parseFeed(sample));
  assert.equal(report.records.filter(r => r.issues.length).length, 4);
  assert.equal(report.identities, 3);
  assert.equal(report.duplicates, 1);
  assert.equal(report.gaps[0].from, "2026-12-02");
  assert.equal(report.coverage.find(c => c.key === "date")?.count, 6);
});

test("BOM, quoted commas, escaped quotes, multiline values, aliases and manual mapping", () => {
  const parsed = parseFeed("\uFEFF" + header.replace("sku", "code") + "\r\n" + row.replace("Fern", '"Fern, ""Shop""\nLtd"'));
  assert.deepEqual(inspectFeed(parsed).missing, ["variant"]);
  parsed.mapping.variant = 3;
  const [first] = inspectFeed(parsed).records;
  assert.equal(first.values.retailer, 'Fern, "Shop"\nLtd');
  assert.deepEqual(first.issues, []);
});

test("duplicates include conflicting prices but isolate market, retailer, product and SKU", () => {
  const report = check(row, row.replace("US,", "us,").replace("12.00", "13"), row.replace("US,", "CA,"),
    row.replace("Fern", "Other"), row.replace(",P,", ",Q,"), row.replace(",V,", ",W,"));
  assert.equal(report.duplicates, 1);
  assert.equal(report.identities, 5);
  assert.deepEqual(report.records.map(r => r.issues.length), [1, 1, 0, 0, 0, 0]);
});

test("gaps sort by date, include leap days, and exclude invalid dates or ragged rows", () => {
  const report = check(row.replace("02-28", "03-02"), row, row.replace("02-28", "02-30"), row.replace("02-28", "02-29") + ",extra");
  assert.deepEqual(report.gaps, [{ identity: ["Fern", "US", "P", "V"], from: "2024-02-29", to: "2024-03-01", days: 2 }]);
  assert.deepEqual(report.records[2].issues, ["Invalid date"]);
  assert.deepEqual(report.records[3].issues, ["Column count differs"]);
});

test("invalid and blank fields stay visible, sold out is a valid observation", () => {
  const report = check("Fern,USA,P,V,2024-02-28,0,ABC,maybe", ",,,,,,,", row.replace("true", "sold out"));
  assert.deepEqual(report.records[0].issues, ["Invalid market", "Invalid price", "Unknown currency", "Unknown availability"]);
  assert.equal(report.records[1].issues.length, 8);
  assert.deepEqual(report.records[2].issues, []);
  assert.equal(report.identities, 1);
  for (const price of ["-2", "$12", "1e2", "0.00001"]) {
    assert.deepEqual(check(row.replace("12.00", price)).records[0].issues, ["Invalid price"]);
  }
  assert.deepEqual(inspectFeed(parseFeed(header + ",list_price\n" + row + ",10")).records[0].issues, ["List below price"]);
});

test("rejects unreadable, ambiguous and oversized feeds without truncation", () => {
  for (const csv of ["", header, "a,A\n1,2", "a,\n1,2", 'a,b\n"bad,x', "a,b\n" + "x".repeat(513) + ",y",
    "a,b\n" + "1,2\n".repeat(10001), "a,b\n1,\0"]) assert.throws(() => parseFeed(csv));
});

import { dailyCuts, starterCSV } from "./feed";

test("starter has 28 days with comparable price movements and no gaps", () => {
  const report = inspectFeed(parseFeed(starterCSV()));
  assert.equal(report.identities, 320);
  assert.equal(report.records.length, 8960);
  assert.equal(report.gaps.length, 0);
  assert.ok(report.records.every(r => !r.issues.length));
  const days = dailyCuts(report);
  assert.equal(days.length, 28);
  assert.equal(days[0].paired, 0);
  assert.ok(days.some(d => d.cuts > 0));
});

test("pairs require consecutive valid in-stock prices, stable currency and identity", () => {
  const next = row.replace("02-28,12", "02-29,10");
  assert.equal(dailyCuts(check(next, row))[1].cuts, 1);
  for (const bad of [row.replace("USD","CAD"), row.replace("Fern","Other"), row.replace("02-28","02-27"),
    row.replace("true","false"), row.replace("12.00","0")]) {
    assert.equal(dailyCuts(check(bad, next)).at(-1)?.paired, 0);
  }
  assert.equal(dailyCuts(check(row,row,next))[0].paired, 0);
});
