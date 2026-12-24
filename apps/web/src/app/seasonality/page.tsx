"use client";

import { useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  compare,
  demo,
  endDate,
  header,
  maxBytes,
  metadata,
  parseSeries,
  startDate,
} from "./model";
import type { Release } from "./model";

const note = "text-sm text-ink/70";
const percent = (value: number | null) =>
  value === null ? "—" : (value > 0 ? "+" : "") + value.toFixed(1) + "%";

function vintage(row?: Release & { count: number }) {
  if (!row) return "—";
  return (
    <>
      {row.value}
      <div className="text-xs text-ink/65">
        {row.date} · v{row.count}
      </div>
    </>
  );
}

export default function Seasonality() {
  const [local, setLocal] = useState<Release[] | null>(null);
  const [cutoff, setCutoff] = useState(endDate);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const rows = compare(local ?? demo, cutoff);
  const paired = rows.filter((row) => row.indexChange !== null);
  const latest = paired.at(-1);

  async function load(file: File) {
    setBusy(true);
    setError("");
    try {
      if (file.size > maxBytes) throw new Error("Choose a CSV up to 512 KiB.");
      setLocal(parseSeries(await file.text()));
    } catch (err) {
      setError(
        (err instanceof Error ? err.message : "Could not read CSV.") + " Previous data retained.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="rounded-full bg-accent/10 px-3 py-1 text-sm font-semibold text-accent">
            {local ? "Local CPI · Unverified · Synthetic prices" : "Demo · Synthetic data"}
          </span>
          <h1 className="mt-3 font-display text-4xl font-bold">Apparel seasonality</h1>
          <p className={note}>
            US monthly comparison · Twelve completed months ending before the cutoff month
          </p>
        </div>
        <label className="text-sm font-semibold">
          Released by
          <input
            type="date"
            className="field"
            min={startDate}
            max={endDate}
            value={cutoff}
            onChange={(event) => setCutoff(event.target.value)}
          />
        </label>
      </header>

      <details className="card p-4 text-sm">
        <summary className="cursor-pointer font-semibold">Use a local CPIAPPNS CSV</summary>
        <p className="my-3">
          Supply one row per publication, including revisions with their own release dates. Example
          with fictional values
        </p>
        <pre className="overflow-auto rounded-lg bg-paper p-3">
          {header}
          {"\n"}
          {metadata},2025-11,2025-12-12,120.1{"\n"}
          {metadata},2026-11,2026-12-12,122.5
        </pre>
        <p className="my-3">
          Up to 512 KiB. The file stays in this tab. Check the source and release history before
          interpreting results.
        </p>
        <input
          type="file"
          accept=".csv,text/csv"
          aria-label="Local CPI CSV"
          className="max-w-full"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void load(file);
          }}
        />
        {error && (
          <p role="alert" className="mt-3 text-red-700">
            {error}
          </p>
        )}
      </details>
      {local && (
        <button
          className="btn"
          disabled={busy}
          onClick={() => {
            setLocal(null);
            setError("");
            setCutoff(endDate);
          }}
        >
          Clear CSV and reset demo
        </button>
      )}

      {!rows.length ? (
        <p role="alert">
          Choose a date from {startDate} through {endDate}.
        </p>
      ) : (
        <>
          <div aria-live="polite" className="text-sm">
            <strong>{paired.length} of 12 months have a year-over-year CPI comparison.</strong>{" "}
            {latest
              ? `Latest pair compares ${latest.month} with the same month one year earlier.`
              : "Both monthly releases must be available by the selected date."}
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {(["index", "price"] as const).map((key) => {
              const index = key === "index";
              return (
                <section key={key} className="card min-w-0 p-5">
                  <h2 className="font-bold">
                    {index ? "US apparel CPI · Index points" : "Synthetic dress panel · USD"}
                  </h2>
                  <p className={note}>
                    {index
                      ? "CPIAPPNS · 1982–84 = 100 · Seasonally unadjusted"
                      : "Mean listed price of the same three fictional dresses"}
                  </p>
                  {latest && (
                    <p className="my-3 text-xl font-bold tabular-nums">
                      {index ? latest.current?.value : "$" + latest.price.toFixed(2)}
                      <span className="ml-3 text-sm font-normal">
                        {percent(index ? latest.indexChange : latest.priceChange)} YoY ·{" "}
                        {latest.month}
                      </span>
                    </p>
                  )}
                  {index && !rows.some((row) => row.current) ? (
                    <p className="py-8">No releases in this window.</p>
                  ) : (
                    <ResponsiveContainer width="100%" height={190}>
                      <LineChart data={rows} margin={{ right: 18, top: 12 }}>
                        <CartesianGrid vertical={false} stroke="#e5e7eb" />
                        <XAxis
                          dataKey="month"
                          fontSize={11}
                          tickFormatter={(month) => month.slice(2)}
                        />
                        <YAxis
                          width={54}
                          fontSize={11}
                          domain={["auto", "auto"]}
                          tickFormatter={(v) => (index ? String(v) : "$" + v)}
                        />
                        <Tooltip />
                        <Line
                          dataKey={index ? "current.value" : "price"}
                          name={index ? "Index points" : "USD"}
                          isAnimationActive={false}
                          strokeWidth={2}
                          stroke={index ? "#4633E8" : "#107466"}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  )}
                </section>
              );
            })}
          </div>
          <p className={note}>
            The CPI tracks changes in a broad apparel basket. Its level has no dollar value. Neither
            year-over-year change measures a discount or verifies a markdown.
          </p>
          <section className="card min-w-0 p-5">
            <h2 className="font-bold">Monthly evidence</h2>
            <p className={note}>
              Each index shows the latest eligible release date and version within the supplied
              history. Prior columns use the same month last year. Dashes indicate missing releases
              or comparisons.
            </p>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full whitespace-nowrap text-right text-sm tabular-nums">
                <thead>
                  <tr>
                    {[
                      "Month",
                      "Index",
                      "Prior index",
                      "CPI YoY",
                      "Price USD",
                      "Prior USD",
                      "Price YoY",
                    ].map((label) => (
                      <th key={label} className="p-2 first:text-left">
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows
                    .slice()
                    .reverse()
                    .map((r) => (
                      <tr key={r.month} className="border-t border-ink/10 [&>*]:p-2">
                        <th scope="row" className="text-left">
                          {r.month}
                        </th>
                        <td>{vintage(r.current)}</td>
                        <td>{vintage(r.prior)}</td>
                        <td>{percent(r.indexChange)}</td>
                        <td>${r.price.toFixed(2)}</td>
                        <td>${r.priorPrice.toFixed(2)}</td>
                        <td>{percent(r.priceChange)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
