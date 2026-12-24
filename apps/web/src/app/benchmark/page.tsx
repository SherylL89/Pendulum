"use client";

import Papa from "papaparse";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

const columns = ["product_name", "sku", "quantity_sold", "revenue", "date"];
type Preview = { file: File; count: number; rows: string[][] };
type Comparison = {
  upload: { filename: string; row_count: number; start: string; end: string } | null;
  accuracy: number | null;
  correlation: number | null;
  unmatched: number;
  items: { product_id: number; product: string; brand: string | null; actual_sales: number; signal_days: number; match: boolean | null }[];
};

async function previewCsv(file: File): Promise<Preview> {
  if (file.size > 5 * 1024 * 1024) throw new Error("Use a CSV no larger than 5 MB.");
  const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  const result = Papa.parse<string[]>(text, { delimiter: ",", skipEmptyLines: true });
  if (result.errors.length) throw new Error("Check the CSV format and quotation marks.");
  const [header, ...rows] = result.data;
  if (header?.length !== columns.length || columns.some((c, i) => header[i].trim() !== c))
    throw new Error("Check the column names and order against the example above.");
  if (!rows.length || rows.length > 10000) throw new Error("Include between 1 and 10,000 sales rows.");
  rows.forEach((row, index) => {
    const [name, sku, quantity, revenue, day] = row.map(s => s.trim());
    if (row.length !== 5 || !name || name.length > 255 || !sku || sku.length > 120 ||
        !/^\d{1,9}$/.test(quantity) || !/^\d{1,12}(\.\d{1,2})?$/.test(revenue) ||
        !/^\d{4}-\d{2}-\d{2}$/.test(day) || day.startsWith("0000") ||
        isNaN(Date.parse(day)) || new Date(day).toISOString().slice(0, 10) !== day)
      throw new Error(`Check the product, SKU, whole units, revenue and YYYY-MM-DD date in row ${index + 2}.`);
  });
  return { file, count: rows.length, rows: rows.slice(0, 5) };
}

function Results({ data }: { data: Comparison }) {
  if (!data.upload) return <p>Your comparison will appear here after your first upload.</p>;
  const { filename, row_count, start, end } = data.upload;
  return (
    <section className="space-y-4">
      <h2 className="font-display font-bold text-2xl">Latest comparison</h2>
      <p className="text-sm break-words">{filename} · {row_count.toLocaleString()} rows · {start} to {end}</p>
      <div className="grid gap-4 sm:grid-cols-3">
        {[["Matched products", data.items.length], ["Correlation", data.correlation?.toFixed(3) ?? "—"],
          ["Accuracy", data.accuracy == null ? "—" : data.accuracy + "%"]].map(([label, value]) => (
          <div key={label} className="card p-5"><p className="text-sm text-ink/70">{label}</p><strong className="text-3xl">{value}</strong></div>
        ))}
      </div>
      {data.unmatched > 0 && <p className="text-sm">{data.unmatched} uploaded product names had no clear match among watched products observed in this period. Include the brand in product_name to help distinguish similar titles.</p>}
      {data.items.length > 0 && <>
        <div className="card overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead><tr>{["Product", "Pendulum Signal", "Actual Sales", "Match?"].map(h => <th key={h} className="p-4">{h}</th>)}</tr></thead>
            <tbody>{data.items.map(item => (
              <tr key={item.product_id} className="border-t border-ink/10">
                <td className="p-4"><strong>{item.product}</strong><div className="text-ink/60">{item.brand}</div></td>
                <td className="p-4">{item.signal_days} signal {item.signal_days === 1 ? "day" : "days"}</td>
                <td className="p-4">{item.actual_sales.toLocaleString()} units</td>
                <td className="p-4">{item.match == null ? "—" : item.match ? "Yes" : "No"}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <div className="text-sm leading-6 text-ink/70">
          <p>We count days with a demand or sellout signal and sum units sold across SKUs. Pearson correlation measures how these vary together. Accuracy is the share of products where both values are above their respective medians or both are at or below them.</p>
          {data.correlation == null && <p>Metrics need at least two matched products with variation in both signal days and units sold.</p>}
          <p>This compares the same period and does not measure future forecast performance.</p>
        </div>
      </>}
    </section>
  );
}

export default function Benchmark() {
  const { data, failed, reload } = useApi<Comparison>("/benchmark/compare");
  const [preview, setPreview] = useState<Preview>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function choose(file: File) {
    setBusy(true);
    setPreview(undefined);
    setError("");
    try { setPreview(await previewCsv(file)); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not read the CSV."); }
    finally { setBusy(false); }
  }

  async function upload() {
    if (!preview) return;
    setBusy(true);
    setError("");
    const form = new FormData();
    form.append("file", preview.file);
    try {
      await api("/benchmark/upload", { method: "POST", body: form });
      setPreview(undefined);
      reload();
    } catch (e) { setError(e instanceof Error ? e.message : "Upload failed."); }
    finally { setBusy(false); }
  }

  return (
    <div className="space-y-6">
      <h1 className="font-display text-4xl font-bold">Benchmark</h1>
      <p>This validates how well our signals predict real demand. Compare sales without connecting your store.</p>
      <section className="card p-6 space-y-4">
        <h2 className="text-xl font-bold">Upload your sales data</h2>
        <p className="text-sm">Use a UTF-8 CSV with up to 10,000 rows (5 MB). Include the brand in the product name when available. Dates use YYYY-MM-DD.</p>
        <code className="block bg-ink/5 rounded-lg p-3 overflow-x-auto text-sm">{columns.join(",")}</code>
        <input type="file" aria-label="Choose sales CSV" accept=".csv,text/csv" disabled={busy}
          className="text-sm file:btn file:mr-3 max-w-full"
          onChange={e => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) choose(file);
          }} />
        {busy && <p role="status">Processing sales data…</p>}
        {error && <p role="alert" className="text-red-700">{error}</p>}
        {preview && <>
          <p className="text-sm break-words">{preview.file.name} · Previewing {preview.rows.length} of {preview.count} rows</p>
          <div className="overflow-x-auto">
            <table className="text-sm text-left w-full">
              <thead><tr>{columns.map(c => <th key={c} className="p-2">{c}</th>)}</tr></thead>
              <tbody>{preview.rows.map((row, i) => <tr className="border-t border-ink/10" key={i}>
                {row.map((cell, j) => <td className="p-2" key={j}>{cell}</td>)}
              </tr>)}</tbody>
            </table>
          </div>
          <button disabled={busy} className="btn-accent" onClick={upload}>Upload and compare</button>
        </>}
      </section>
      {failed ? <button className="btn" onClick={reload}>Retry comparison</button> : data ? <Results data={data} /> : <p>Loading comparison…</p>}
    </div>
  );
}
