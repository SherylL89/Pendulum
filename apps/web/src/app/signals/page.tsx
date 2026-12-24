"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import SignalEvidence, { ConfidenceChip } from "@/components/SignalEvidence";
import Swatch from "@/components/Swatch";
import { formatDate, formatSummary, TYPE_LABEL, type SignalList } from "@/lib/signals";
import { useApi } from "@/lib/useApi";

const PAGE = 50;
const WINDOW_DAYS = 14;
const SORTS = [
  { key: "date", label: "Newest first" },
  { key: "confidence", label: "Highest confidence" },
];
const NO_FILTERS = { confidence: "", signal_type: "", brand: "", category: "" };

function Filter({ label, value, options, onChange }: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="border border-ink/15 rounded-lg px-3 py-1.5 text-sm bg-white max-w-48"
    >
      <option value="">{label}</option>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

const same = (values: string[]) => values.map((v) => ({ value: v, label: v }));

export default function Signals() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [sort, setSort] = useState("date");
  const [offset, setOffset] = useState(0);
  const [choices, setChoices] = useState<{ brands: string[]; categories: string[] }>({ brands: [], categories: [] });

  const q = new URLSearchParams({ sort, limit: String(PAGE), offset: String(offset) });
  Object.entries(filters).forEach(([key, value]) => value && q.set(key, value));
  const { data, failed } = useApi<SignalList>(`/signals?${q}`);

  // Kept while the next list loads, so the selects do not lose their options.
  useEffect(() => {
    if (data) setChoices({ brands: data.brands, categories: data.categories });
  }, [data]);

  const filtered = Object.values(filters).some(Boolean);
  const setFilter = (key: keyof typeof NO_FILTERS) => (value: string) => {
    setFilters({ ...filters, [key]: value });
    setOffset(0);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-4xl font-bold">Signals</h1>
        <p className="mt-2 text-sm text-ink/60 max-w-2xl">
          Observed availability changes at the sources you watch, and the demand inferred from them.
          Stores show whether a size is available, not how many units they have.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-1">
          {SORTS.map((s) => (
            <button
              key={s.key}
              aria-pressed={sort === s.key}
              onClick={() => { setSort(s.key); setOffset(0); }}
              className={`px-3 py-1.5 rounded-lg border text-sm ${sort === s.key ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"}`}
            >
              {s.label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2 ml-auto">
          <Filter label="All confidence levels" value={filters.confidence} onChange={setFilter("confidence")}
            options={[{ value: "high", label: "High" }, { value: "medium", label: "Medium" }, { value: "low", label: "Low" }]} />
          <Filter label="All signal types" value={filters.signal_type} onChange={setFilter("signal_type")}
            options={Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label }))} />
          <Filter label="All brands" value={filters.brand} onChange={setFilter("brand")} options={same(choices.brands)} />
          <Filter label="All categories" value={filters.category} onChange={setFilter("category")} options={same(choices.categories)} />
        </div>
      </div>

      {failed && <p role="alert">Unable to load data.</p>}
      {!data && !failed && <p className="text-sm text-ink/60">Loading signals…</p>}

      {data && data.tracking.sources > 0 && data.tracking.complete_days < WINDOW_DAYS && (
        <p className="text-sm text-ink/60">
          Collected {data.tracking.complete_days} of {WINDOW_DAYS} days. Signals look back {WINDOW_DAYS} days,
          so expect fewer until then.
        </p>
      )}

      {data && data.total === 0 && (
        <div className="card p-8 text-sm">
          {data.tracking.sources === 0 ? (
            <p>Your watchlist has no sources yet. Signals appear once it does.</p>
          ) : filtered ? (
            <p>
              No signals match these filters.{" "}
              <button onClick={() => { setFilters(NO_FILTERS); setOffset(0); }} className="text-accentDark font-medium hover:underline">
                Clear filters
              </button>
            </p>
          ) : data.tracking.complete_days < 2 ? (
            <div className="space-y-3">
              <h2 className="text-lg font-semibold">Watching for availability changes</h2>
              <p>Signals need complete collections on two different days. Refreshing twice today updates today’s snapshot.</p>
              {!data.tracking.complete_days && <Link href="/dashboard" className="btn">Go to dashboard →</Link>}
              <div className="border-t border-ink/10 pt-4"><span className="chip mr-2">Example · Restock</span>Ribbed cardigan · Size M is available again.</div>
            </div>
          ) : (
            <p>No sellouts or restocks observed yet.</p>
          )}
        </div>
      )}

      {data && data.items.length > 0 && (
        <ul className="card divide-y divide-ink/10">
          {data.items.map((s) => (
            <li key={`${s.product_id}-${s.signal_type}`} className="p-5 flex gap-4">
              <Swatch hue={(s.product_id * 47) % 360} src={s.image_url} className="h-20 w-16 shrink-0" />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                  <div className="min-w-0">
                    <Link href={`/signals/${s.product_id}`} className="font-semibold hover:underline">{s.name}</Link>
                    <div className="text-sm text-ink/60">{[s.brand, s.category].filter(Boolean).join(", ")}</div>
                  </div>
                  <div className="flex items-center gap-3 text-sm">
                    <span className="font-semibold">{TYPE_LABEL[s.signal_type]}</span>
                    <ConfidenceChip value={s.confidence} />
                    <time dateTime={s.observed_on} className="text-ink/60">{formatDate(s.observed_on)}</time>
                  </div>
                </div>
                <p className="mt-2 text-sm">{formatSummary(s.summary)}</p>
                <details className="mt-2">
                  <summary className="cursor-pointer text-sm text-accentDark font-medium w-fit">Show evidence</summary>
                  <div className="mt-2"><SignalEvidence changes={s.evidence} currency={s.currency} /></div>
                </details>
              </div>
            </li>
          ))}
        </ul>
      )}

      {data && data.total > PAGE && (
        <div className="flex items-center gap-3 text-sm">
          <button disabled={offset === 0} onClick={() => setOffset(offset - PAGE)} className="btn !py-1.5 disabled:opacity-40 disabled:pointer-events-none">Previous</button>
          <span>{offset + 1} to {offset + data.items.length} of {data.total}</span>
          <button disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)} className="btn !py-1.5 disabled:opacity-40 disabled:pointer-events-none">Next</button>
        </div>
      )}
    </div>
  );
}
