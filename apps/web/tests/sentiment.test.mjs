import test from "node:test";
import assert from "node:assert/strict";
import { fixtures } from "../src/app/sentiment/fixtures.ts";
import { preview, maxBytes } from "../src/app/sentiment/preview.ts";

const parse = (csv, tenant = 1) => preview(csv, tenant, "Generic CSV");
const topic = (r, name) => r.topics.find(t => t.name === name);

test("all synthetic formats reconcile every row and every mentioned topic", () => {
  for (const [source, csv] of Object.entries(fixtures)) {
    const r = preview(csv, 1, source);
    assert.equal(r.included, source === "Generic CSV" ? 8 : 3);
    assert.equal(r.included + r.restricted + r.otherLanguage + r.invalid + r.unmatched + r.duplicate, r.rows);
    assert.equal(r.dated, r.included);
    assert.equal(r.coverage.rating, r.included);
    for (const t of r.topics) {
      assert.equal(t.mentions, t.first + t.second + t.trueSize + t.mixed + t.unknown);
      assert.ok(t.mentions <= r.included);
    }
    assert.deepEqual(preview(csv, 1, source), r);
  }
});

test("fit denominator and directional labels stay distinct from fabric sentiment", () => {
  const r = parse(fixtures["Generic CSV"]);
  assert.deepEqual(topic(r, "Fit"), { name: "Fit", mentions: 5, first: 2, second: 1, mixed: 0, trueSize: 1, unknown: 1 });
  assert.equal(topic(r, "Return or exchange").mentions, 2);
  assert.equal(topic(r, "Fabric feel").mixed, 1);
  const single = parse('product_id,text,rating\nx,"Beautiful fabric,\nbut runs small",1');
  assert.equal(topic(single, "Fabric feel").first, 1);
  assert.equal(topic(single, "Fit").first, 1);
});

test("mixed signals, negation and unmentioned topics", () => {
  const r = parse("product_id,text\na,Large but tight\nb,Not too small\nc,Not worth it");
  assert.equal(topic(r, "Fit").mixed, 1);
  assert.equal(topic(r, "Fit").unknown, 1);
  assert.equal(topic(r, "Value").second, 1);
  assert.equal(topic(r, "Length").mentions, 0);
});

test("strict tenant boundary, including mixed and blank markers", () => {
  const csv = "tenant_id,product_id,text\n1,A,Soft";
  assert.equal(parse(csv).included, 1);
  assert.throws(() => parse(csv, 2));
  assert.throws(() => parse(csv + "\n2,A,Soft"));
  assert.throws(() => parse(csv + "\n,A,Soft"));
  assert.throws(() => parse("tenantID,workspace_id,product_id,text\n1,2,A,Soft"));
  assert.equal(parse(csv.replace("1,A", "2,A"), 2).included, 1);
});

test("privacy, site exclusions, missing products and language", () => {
  const r = parse(`product_id,text,visibility,isPrivate,language,type
A,Small,private,false,en,product
A,Small,public,true,en,product
A,Soft,,false,en,product
A,Soft,public,false,fr,product
A,Soft,public,false,en,Site Review
,Soft,public,false,en,product
A,,public,false,en,product`);
  assert.deepEqual([r.included,r.restricted,r.otherLanguage,r.unmatched,r.invalid], [0,3,1,2,1]);
});

test("results contain no arbitrary strings, review details or personal fields", () => {
  const r = parse("review_id,product_id,variant,reviewer_name,email,text,source,date\nSECRET1,SECRET2,SECRET3,SECRET4,SECRET5,SECRET6 small@example.org +1 555 222 3333,SECRET7,2026-02-30");
  assert.doesNotMatch(JSON.stringify(r), /SECRET|example|555/);
  assert.equal(topic(r, "Fit").mentions, 0);
  assert.equal(r.dated, 0);
});

test("deduplicate IDs and same-day syndicated copies, retain other dates", () => {
  const r = parse(`review_id,product_id,date,text
1,A,2026-02-02,Soft fabric
1,B,2026-02-02,Changed text
2,B,2026-02-02,SOFT   fabric
3,B,2026-02-03,Soft fabric`);
  assert.deepEqual([r.duplicate,r.included,r.start,r.end], [2,2,"2026-02-02","2026-02-03"]);
});

test("reject malformed, ambiguous and oversized inputs", () => {
  for (const csv of ["", "email\nx", "text,text\nx,y", 'text,product_id\n"oops,x', "text,product_id\nx,y,z",
    "text,product_id\n" + "x,y\n".repeat(5001), "x".repeat(maxBytes+1)]) {
    assert.throws(() => parse(csv));
  }
});

test("rendered preview discloses denominators, caveats and zero coverage", async () => {
  // Compile the standalone TSX presentation in memory with the app's TypeScript.
  const { readFileSync } = await import("node:fs");
  const { createRequire } = await import("node:module");
  const require = createRequire(import.meta.url);
  const ts = require("typescript");
  const React = require("react");
  const { renderToStaticMarkup } = require("react-dom/server");
  const source = readFileSync(new URL("../src/app/sentiment/Results.tsx", import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  });
  const exports = {};
  new Function("require", "exports", outputText)(require, exports);
  const render = data => renderToStaticMarkup(React.createElement(exports.default, { data, demo: true }));
  const html = render(parse(fixtures["Generic CSV"]));
  assert.match(html, /Demo · Synthetic data/);
  assert.match(html, /5 of 8 \(62.5%\)/);
  assert.match(html, /2 of 5 \(40.0%\)/);
  assert.match(html, /share of units returned/);
  assert.doesNotMatch(html, /Beautiful fabric/);
  const empty = render(parse("product_id,text\n,Soft"));
  assert.match(empty, /0 of 1 rows included/);
  assert.doesNotMatch(empty, /<table|NaN|Infinity/);
});
