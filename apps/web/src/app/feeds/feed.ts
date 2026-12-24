import Papa from "papaparse";

export const sample = `Retailer,Market,Style,SKU,Date,Price,List price,Currency,Stock,Size
Fern Studio,US,D12,D12-S,2026-12-01,89,110,USD,in stock,S
Fern Studio,US,D12,D12-S,2026-12-03,79,110,USD,out of stock,S
Fern Studio,US,D12,D12-M,2026-12-01,89,110,USD,in stock,M
Fern Studio,US,D12,D12-M,2026-12-01,89,110,USD,in stock,M
Fern Studio,US,D12,D12-M,2026-12-02,0,110,,unknown,M
Fern Studio,CA,D12,D12-S,2026-12-01,125,150,CAD,in stock,S
Fern Studio,CA,D12,,,125,150,CAD,in stock,M`;

const aliases = {
  retailer: ["retailer", "store", "source"],
  market: ["market", "country", "country_code"],
  product: ["product_id", "style", "style_id", "product"],
  variant: ["variant_id", "sku", "variant"],
  date: ["date", "observed_at", "observed_date", "snapshot_date"],
  price: ["price", "current_price", "selling_price"],
  currency: ["currency", "currency_code"],
  availability: ["availability", "stock", "in_stock", "available"],
  list: ["list_price", "compare_at_price", "original_price"],
  size: ["size", "variant_size"],
};
export type Field = keyof typeof aliases;
export const fields = Object.keys(aliases) as Field[];
export const labels = {
  retailer: "Retailer", market: "Market", product: "Product ID", variant: "Variant ID",
  date: "Date", price: "Price", currency: "Currency", availability: "Availability",
  list: "List price", size: "Size",
};
export const optional = (key: Field) => key === "list" || key === "size";
type Mapping = Record<Field, number>;
const normalize = (s: string) => s.trim().toLowerCase().replace(/[ -]+/g, "_");

export function parseFeed(csv: string) {
  if (csv.length > 2_000_000 || /[\0\uFFFD]/.test(csv)) throw Error("Choose a UTF-8 CSV up to 2 MB.");
  const rows: string[][] = [];
  Papa.parse<string[]>(csv, {
    delimiter: ",", skipEmptyLines: true,
    step({ data, errors }, parser) {
      if (errors.length) throw Error("Check quotation marks in CSV record " + (rows.length + 1) + ".");
      if (data.length > 60 || data.some(cell => cell.length > 512)) throw Error("Use up to 60 columns and 512 characters per cell.");
      rows.push(data.map(cell => cell.trim()));
      if (rows.length > 10001) parser.abort();
    },
  });
  if (rows.length > 10001) throw Error("Choose a sample with up to 10,000 data rows.");
  const headers = rows.shift();
  if (!headers || !rows.length || headers.length < 2) throw Error("Include comma-separated headers and at least one data row.");
  const names = headers.map(normalize);
  if (names.includes("") || new Set(names).size !== names.length) throw Error("Give each column a unique, nonempty header.");
  const mapping = {} as Mapping;
  for (const key of fields) {
    mapping[key] = aliases[key].map(alias => names.indexOf(alias)).find(i => i >= 0) ?? -1;
  }
  return { headers, rows, mapping };
}

const currencies = new Set(Intl.supportedValuesOf("currency"));
const regions = new Intl.DisplayNames("en", { type: "region", fallback: "none" });
const stock = new Set(["in_stock", "out_of_stock", "sold_out", "available", "unavailable", "true", "false", "yes", "no", "1", "0"]);
const money = (s: string) => /^\d+(\.\d{1,4})?$/.test(s) && Number(s) > 0 && Number(s) < Number.MAX_SAFE_INTEGER;
const day = 86400000;
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);

export function inspectFeed({ headers, rows, mapping }: ReturnType<typeof parseFeed>) {
  const missing = fields.filter(key => !optional(key) && mapping[key] < 0);
  const seen = new Map<string, number[]>();
  const series = new Map<string, { identity: string[], dates: Set<number> }>();
  const records = rows.map((row, index) => {
    const values = {} as Record<Field, string>;
    const issues: string[] = [];
    if (row.length !== headers.length) issues.push("Column count differs");
    for (const key of fields) {
      values[key] = row[mapping[key]] ?? "";
      if (!optional(key) && !values[key]) issues.push("Missing " + labels[key].toLowerCase());
    }
    values.market = values.market.toUpperCase();
    values.currency = values.currency.toUpperCase();
    const { retailer, market, product, variant, date, price, currency, availability, list } = values;
    const validMarket = /^[A-Z]{2}$/.test(market) && market !== "ZZ" && regions.of(market);
    if (market && !validMarket) issues.push("Invalid market");
    const time = Date.parse(date);
    const validDate = /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(time) && iso(time) === date;
    if (date && !validDate) issues.push("Invalid date");
    if (price && !money(price)) issues.push("Invalid price");
    if (list && !money(list)) issues.push("Invalid list price");
    else if (list && money(price) && Number(list) < Number(price)) issues.push("List below price");
    if (currency && !currencies.has(currency)) issues.push("Unknown currency");
    if (availability && !stock.has(normalize(availability))) issues.push("Unknown availability");

    if (retailer && validMarket && product && variant && validDate && row.length === headers.length) {
      const identity = [retailer, market, product, variant];
      const id = JSON.stringify(identity);
      if (!series.has(id)) series.set(id, { identity, dates: new Set() });
      series.get(id)!.dates.add(time);
      const key = JSON.stringify([...identity, date]);
      if (!seen.has(key)) seen.set(key, []);
      seen.get(key)!.push(index);
    }
    return { values, issues, number: index + 2 };
  });

  let duplicates = 0;
  for (const group of seen.values()) {
    if (group.length < 2) continue;
    duplicates += group.length - 1;
    for (const i of group) records[i].issues.push("Duplicate key · first record " + (group[0] + 2));
  }
  // Count ranges arithmetically so distant dates cannot expand into millions of rows.
  const gaps: { identity: string[], from: string, to: string, days: number }[] = [];
  for (const { identity, dates } of series.values()) {
    const sorted = Array.from(dates).sort((a, b) => a - b);
    sorted.slice(1).forEach((time, i) => {
      const days = (time - sorted[i]) / day - 1;
      if (days) gaps.push({ identity, from: iso(sorted[i] + day), to: iso(time - day), days });
    });
  }
  const coverage = fields.map(key => ({ key, count: records.filter(r => r.values[key]).length }));
  return { records, missing, duplicates, gaps, coverage, identities: series.size };
}

// Reproducible 28-day benchmark. Every row identifies a fictional store.
export function starterCSV() {
  const lines = ["retailer,market,product_id,variant_id,date,price,currency,availability,list_price,size"];
  const kinds = ["LinenDress", "CottonShirt", "Denim", "WoolCoat"];
  for (let d = 0; d < 28; d++) {
    const date = iso(Date.UTC(2026, 10, 1 + d));
    for (let store = 0; store < 5; store++) {
      for (let i = 0; i < 32; i++) {
        const style = kinds[i % 4] + "-" + (i + 1);
        const list = [140, 80, 120, 240][i % 4] + 15 * store + Math.floor(i / 4) * 5;
        const starts = 3 + (i * 7 + store * 11) % 37;
        const discount = d < starts ? 0 : d >= starts + 9 ? 35 : 20;
        for (const size of ["S", "M"]) {
          const stock = (i * 3 + store + d + (size === "M" ? 5 : 0)) % 19 > 1;
          lines.push(["Synthetic Studio " + (store + 1), "US", style, style + "-" + size,
            date, (list * (100 - discount) / 100).toFixed(2), "USD", stock ? "in_stock" : "out_of_stock", list, size].join(","));
        }
      }
    }
  }
  return lines.join("\n");
}

export function dailyCuts(report: ReturnType<typeof inspectFeed>) {
  const prior = new Map<string, number>();
  const days = new Map<string, { date: string; seen: number; paired: number; cuts: number }>();
  for (const { values: v, issues } of report.records) {
    if (issues.length || !["in_stock","available","yes","true","1"].includes(normalize(v.availability))) continue;
    const identity = [v.retailer, v.market, v.product, v.variant, v.currency];
    const today = days.get(v.date) ?? { date: v.date, seen: 0, paired: 0, cuts: 0 };
    today.seen++;
    days.set(v.date, today);
    prior.set(JSON.stringify([...identity, v.date]), Number(v.price));
  }
  for (const [key, price] of prior) {
    const identity = JSON.parse(key) as string[];
    const date = identity.pop()!;
    const yesterday = iso(Date.parse(date) - day);
    const previous = prior.get(JSON.stringify([...identity, yesterday]));
    if (previous == null) continue;
    const today = days.get(date)!;
    today.paired++;
    if (price < previous) today.cuts++;
  }
  return Array.from(days.values()).sort((a,b) => a.date.localeCompare(b.date));
}
