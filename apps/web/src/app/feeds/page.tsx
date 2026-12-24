"use client";

import { useMemo, useState } from "react";
import { dailyCuts, starterCSV, fields, inspectFeed, labels, optional, parseFeed, sample, type Field } from "./feed";

const rights = [
  "The supplier authorizes access and analysis for these retailers and markets.",
  "Storage, history retention and deletion terms are documented.",
  "Customer display and sharing of derived results are permitted.",
  "Image and text reuse is licensed or excluded from the pilot.",
];
const demo = parseFeed(sample);
const pageSize = 20;

export default function Feeds() {
  const [source, setSource] = useState({ name: "", feed: demo });
  const [starter, setStarter] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);

  async function load(file: File) {
    setStarter(false);
    setBusy(true);
    setError("");
    try {
      if (file.size > 2_000_000) throw Error("Choose a CSV up to 2 MB.");
      const feed = parseFeed(await file.text());
      setRevision(r => r + 1);
      setSource({ name: file.name, feed });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read this file.");
      setSource({ name: "", feed: demo });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6 text-sm">
      <header className="space-y-2">
        <h1 className="font-display text-4xl font-bold">Retailer feeds</h1>
        <p>Preview an authorized CSV in this tab. Nothing is uploaded, saved or published.</p>
      </header>
      <div className="card flex flex-wrap items-center gap-4 p-5">
        <div className="flex-1 min-w-0 basis-64">
          <p className="text-accent font-bold break-all" role="status">
            {busy ? "Reading CSV…" : error ? "File rejected" : starter ? "Synthetic · 5 fictional stores · 28 days" : source.name ? "Local preview · " + source.name : "Demo · Synthetic data"}
          </p>
          <p className="mt-1 text-ink/70">UTF-8 CSV · 2 MB · up to 10,000 rows</p>
          {error && <p role="alert" className="text-red-700 mt-2">{error}</p>}
        </div>
        <button className="btn-accent" disabled={busy} onClick={() => {
          setError("");
          setStarter(true);
          setSource({ name: "", feed: parseFeed(starterCSV()) });
          setRevision(r => r + 1);
        }}>Explore 28 synthetic days</button>
        {starter && <button className="btn" onClick={() => {
          const link = document.createElement("a");
          link.href = URL.createObjectURL(new Blob([starterCSV()], { type: "text/csv" }));
          link.download = "pendulum-synthetic-28-days.csv";
          link.click();
          setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        }}>Download demo CSV</button>}
        <label className="btn cursor-pointer focus-within:ring-2 ring-offset-2 ring-accent">
          Choose CSV
          <input className="sr-only" type="file" disabled={busy} accept=".csv,text/csv" onChange={e => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void load(file);
          }} />
        </label>
        <button className="btn" disabled={busy} onClick={() => {
          setError("");
          setStarter(false);
          setSource({ name: "", feed: demo });
          setRevision(r => r + 1);
        }}>Reset to demo</button>
      </div>
      {!busy && !error && <Preview key={revision} initial={source.feed} />}
    </div>
  );
}

function Preview({ initial }: { initial: ReturnType<typeof parseFeed> }) {
  const [mapping, setMapping] = useState(initial.mapping);
  const [checked, setChecked] = useState<boolean[]>(rights.map(() => false));
  const [issuesOnly, setIssuesOnly] = useState(false);
  const [start, setStart] = useState(0);
  const report = useMemo(() => inspectFeed({ ...initial, mapping }), [initial, mapping]);
  const days = useMemo(() => dailyCuts(report), [report]);
  const recent = days.slice(-28);
  const peak = Math.max(1, ...recent.map(d => d.cuts));
  const { records, gaps, missing } = report;
  const flagged = records.filter(r => r.issues.length);
  const shown = issuesOnly ? flagged : records;
  const gapDays = gaps.reduce((n, gap) => n + gap.days, 0);

  function assign(key: Field, column: number) {
    const next = { ...mapping };
    for (const field of fields) if (next[field] === column) next[field] = -1;
    next[key] = column;
    setMapping(next);
    setStart(0);
    setIssuesOnly(false);
  }

  return <>
    <dl aria-live="polite" className="card grid grid-cols-2 lg:grid-cols-4 gap-5 p-5">
      {[
        ["Rows with issues", flagged.length + " / " + records.length],
        ["Dated variants", report.identities],
        ["Extra duplicates", report.duplicates],
        ["Missing variant days", report.identities ? gapDays : "Unknown"],
      ].map(([title, value]) => <div key={title}>
        <dt className="text-ink/70">{title}</dt>
        <dd className="text-2xl font-bold tabular-nums">{value}</dd>
      </div>)}
    </dl>

    {recent.length > 1 && <section className="card p-5 space-y-3">
      <h2 className="text-xl font-bold">Observed price cuts</h2>
      <p className="text-ink/75">{recent[0].date} to {recent[recent.length - 1].date} · Only valid, in-stock variants matched across consecutive days in the same store, market and currency.</p>
      <div className="flex items-end gap-1 h-24 border-b border-ink/20" aria-hidden="true">
        {recent.map(d => <div key={d.date} className="flex-1 bg-accent rounded-t-sm"
          title={d.date + " · " + (d.paired ? d.cuts + " cuts from " + d.paired + " pairs" : "No pairs")}
          style={{ height: d.paired ? Math.max(2, d.cuts * 100 / peak) + "%" : "0%" }} />)}
      </div>
      <p className="font-bold">{recent.reduce((n,d) => n+d.cuts,0)} variant price cuts across {recent.reduce((n,d) => n+d.paired,0).toLocaleString()} daily comparisons</p>
      <details><summary className="cursor-pointer text-accent font-semibold">Daily coverage and cuts</summary>
        <table className="w-full text-left text-xs sm:text-sm mt-2">
          <thead><tr><th>Date</th><th>In stock</th><th>Paired</th><th>Cuts</th></tr></thead>
          <tbody>{recent.map(d => <tr key={d.date}><td>{d.date}</td><td>{d.seen}</td><td>{d.paired}</td><td>{d.paired ? d.cuts : "—"}</td></tr>)}</tbody>
        </table>
      </details>
    </section>}
    <section className="card p-5 space-y-4">
      <h2 className="text-xl font-bold">Column mapping</h2>
      <p>Counts show filled cells before validation. Each column can serve one field. Reassigning it clears the previous selection.</p>
      {missing.length > 0 && <p role="alert" className="text-red-700">Required fields without a column · {missing.map(k => labels[k]).join(", ")}</p>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {report.coverage.map(({ key, count }) => <label key={key} className="min-w-0">
          <span className="font-bold">{labels[key]}</span>{optional(key) && " (optional)"}
          <select className="field" aria-label={labels[key]} value={mapping[key]} onChange={e => assign(key, Number(e.target.value))}>
            <option value={-1}>Unmapped</option>
            {initial.headers.map((header, i) => <option key={i} value={i}>{header}</option>)}
          </select>
          <span className={count === records.length || optional(key) ? "text-ink/70" : "text-amber-800"}>
            {mapping[key] < 0 ? "No column" : count + " / " + records.length + " filled"}
          </span>
        </label>)}
      </div>
      <details>
        <summary className="cursor-pointer font-semibold text-accent">Accepted values</summary>
        <p className="mt-2">Use two-letter selling markets, YYYY-MM-DD dates, positive decimal prices with up to four fractional digits, and currency codes such as USD. Use in stock, out of stock, sold out, available, unavailable, yes/no, true/false or 1/0. Keep IDs stable across dates.</p>
      </details>
    </section>

    <section className="card p-5 space-y-3">
      <div className="flex flex-wrap justify-between gap-3">
        <h2 className="text-xl font-bold">Row preview</h2>
        <label className="flex gap-2 items-center">
          <input type="checkbox" className="accent-accent" checked={issuesOnly} onChange={e => {
            setIssuesOnly(e.target.checked);
            setStart(0);
          }} /> Issues only
        </label>
      </div>
      <p>Each retailer, market, product and variant should appear once per day. All copies of a duplicate are flagged.</p>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Mapped CSV rows">
        <table className="w-full text-left">
          <thead className="bg-paper"><tr>
            {["Record", "Retailer / market", "Product / variant", "Date", "Price / list", "Availability", "Checks"].map(t => <th key={t} className="p-3 whitespace-nowrap">{t}</th>)}
          </tr></thead>
          <tbody>
            {shown.slice(start, start + pageSize).map(({ values: v, number, issues }) => <tr key={number} className="border-t align-top">
              <td className="p-3">{number}</td>
              <td className="p-3 break-words max-w-48">{v.retailer || "—"}<br />{v.market || "—"}</td>
              <td className="p-3 break-words max-w-48">{v.product || "—"}<br />{v.variant || "—"} {v.size && "· " + v.size}</td>
              <td className="p-3 min-w-32 max-w-48 break-words">{v.date || "—"}</td>
              <td className="p-3 break-words max-w-48">{v.currency || "—"} {v.price || "—"}<br />{v.list || "—"}</td>
              <td className="p-3 break-words max-w-48">{v.availability || "—"}</td>
              <td className="p-3 min-w-44">{issues.length ? <ul className="text-amber-800">{issues.map(issue => <li key={issue}>{issue}</li>)}</ul> : <span className="text-emerald-700">Valid</span>}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      {!shown.length && <p>No rows with issues.</p>}
      {shown.length > pageSize && <div className="flex flex-wrap items-center gap-3">
        <button className="btn disabled:opacity-40" disabled={!start} onClick={() => setStart(start - pageSize)}>Previous</button>
        {start + 1}–{Math.min(start + pageSize, shown.length)} of {shown.length}
        <button className="btn disabled:opacity-40" disabled={start + pageSize >= shown.length} onClick={() => setStart(start + pageSize)}>Next</button>
      </div>}
      <h3 className="font-bold">Daily coverage gaps</h3>
      <p>Only complete identities with valid dates and matching column counts contribute. Missing days between first and last sightings are unknown. Stock flags cannot establish sales.</p>
      {!report.identities ? <p>Insufficient dated records.</p> : !gaps.length ? <p>No internal gaps found.</p> :
        <ul className="max-h-48 overflow-auto text-amber-800 break-words">{gaps.map(({ identity, from, to, days }, i) =>
          <li key={i}>{identity.join(" / ")} · {from}{days > 1 && " through " + to} ({days} missing {days === 1 ? "day" : "days"})</li>)}</ul>}
      <p className="text-ink/70">Catalog coverage and price agreement remain unverified. The pilot requires a category reference for 95% coverage and independent checks for 98% exact price agreement.</p>
    </section>

    <section className="card p-5 space-y-3">
      <h2 className="text-xl font-bold">Rights checklist · {checked.filter(Boolean).length} / {rights.length}</h2>
      <p>Review supplier terms separately. These temporary checks grant no permissions.</p>
      {rights.map((text, i) => <label key={text} className="flex items-start gap-3">
        <input type="checkbox" className="mt-1 accent-accent" checked={checked[i]} onChange={() => setChecked(checked.map((v, j) => i === j ? !v : v))} />
        {text}
      </label>)}
    </section>
  </>;
}
