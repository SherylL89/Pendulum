"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatPrice } from "@/lib/signals";

type Metrics = {
  styles: number; categories: number; colors: number; variants: number; eligible: number;
  new: number; pending: number; baseline: number; returning: number; cuts: number;
  median_cut: number | null; censored: number; discounted: number; unknown: number;
  unmeasured: number; held: number; assessed: number;
};
type Summary = Pick<Metrics, "styles" | "categories" | "variants"> & {
  as_of: string | null; stores: number; watched: number;
};
type Range = { min: number; q1: number; median: number; q3: number; max: number };
type Store = {
  id: number; url: string; latest: string | null; scope: string | null; stale: boolean;
  matched?: boolean; included?: boolean; metrics?: Metrics; prices?: Range; complete_days?: number;
};
type Style = {
  id: number; title: string; source_id: number; external_id: string;
  brand: string; category: string; subcategory: string; material: string; silhouette: string;
  color: string[]; color_history: Record<string, { first: string; last: string; sightings: number; status: string }>;
  first: string; last: string; age: number; sightings: number; baseline: number;
  status: string; scope: string | null; price: number | null; truncated: boolean;
  timing: { state: string; days?: number; variant?: number; on?: string; before?: number; after?: number };
};
type Report = {
  as_of: string | null; since: string | null; stores: Store[]; matched: number;
  current_matched: number; previous: number; missing: number; metrics: Metrics;
  mix: { label: string; count: number; delta: number | null; paired: number; previous: number;
    stores: Record<number, number> }[];
  prices: (Range & { scope: string; count: number })[];
  by_category: (Metrics & { category: string })[];
  options: Record<string, string[]>; total: number; items: Style[];
};
const dimensions = ["category", "subcategory", "brand", "material", "color", "silhouette"];
const statuses = ["confirmed new", "pending", "baseline", "established", "returning", "missing"];
const timing = ["observed cut", "censored", "discounted at entry", "unknown reference", "unmeasured"];
const pageSize = 25;
const name = (s: Store) => s.url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
const money = (value: number, scope: string) => formatPrice(value, scope.slice(-3));
const share = (n: number, total: number) => total ? (100 * n / total).toFixed(1) + "%" : "—";
const table = "w-full text-sm whitespace-nowrap text-right [&_th]:font-semibold [&_th]:text-ink/70 [&_th]:p-3 [&_td]:p-3 [&_tr]:border-b [&_tr]:border-ink/10 [&_tr>*:first-child]:text-left";
const hint = "text-sm text-ink/70";
const title = "font-display font-bold text-xl";

function Select({ label, choices, value, change, all = true }: {
  label: string; choices: string[]; value: string; change: (v: string) => void; all?: boolean;
}) {
  return <label className="block min-w-0 text-sm font-semibold">
    <span className="capitalize">{label}</span>
    <select className="field truncate" value={value} onChange={e => change(e.target.value)}>
      {all && <option value="">All</option>}
      {[...new Set([...choices, ...(value ? [value] : [])])].map(x => <option key={x}>{x}</option>)}
    </select>
  </label>;
}

function Evidence({ row, store }: { row: Style; store: Store }) {
  const t = row.timing;
  return <li className="grid gap-3 py-4 text-sm md:grid-cols-[1.3fr_1fr_1fr]">
    <div className="min-w-0 break-words">
      <Link className="font-bold text-accent hover:underline" href={`/product/${row.id}`}>{row.title}</Link>
      <p>{row.brand} · {name(store)}</p>
      <p className={hint}>{row.category} / {row.subcategory} · {row.material} · {row.silhouette}</p>
      <p>{row.color.join(", ")}</p>
      <details className="mt-1">
        <summary className="cursor-pointer">Source ID and color history</summary>
        <p>{row.external_id}</p>
        {Object.entries(row.color_history).map(([k, v]) =>
          <p key={k}>{k} · {v.status} · {v.first} to {v.last} · {v.sightings} sightings</p>)}
        {!Object.keys(row.color_history).length && <p>No variant colors recorded.</p>}
      </details>
    </div>
    <div>
      <span className="chip capitalize">{row.status}</span>
      <p className="mt-1">{row.truncated ? "Seen before this window" : "First seen " + row.first}</p>
      <p>Last seen {row.last}</p>
      <p>{row.truncated && "≥ "}{row.age} days old · {row.sightings} sightings</p>
      <p className={hint}>{row.baseline}/28 prior complete days</p>
    </div>
    <div>
      <p className="font-semibold">{row.price !== null && row.scope ? money(row.price, row.scope) + " · " + row.scope : "No comparable price"}</p>
      <p className="capitalize">{t.state}{t.days !== undefined && " · " + t.days + "d"}</p>
      {t.on && <p className={hint}>Variant #{t.variant} · {t.on}</p>}
      {t.before && t.after && row.scope && <p>{money(t.before, row.scope)} → {money(t.after, row.scope)}</p>}
    </div>
  </li>;
}

function Totals({ counts }: { counts?: Summary | Metrics }) {
  const values = [
    ["Styles", counts?.styles], ["Known categories", counts?.categories],
    ["Style colors", counts && "colors" in counts ? counts.colors : undefined],
    ["Variants", counts?.variants],
  ] as const;
  return <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {values.map(([label, n]) => <div key={label} className="card min-w-0 p-4">
      <p className={hint}>{label}</p>
      {n === undefined
        ? <div className="mt-2 h-6 w-3/4 rounded bg-ink/10 motion-safe:animate-pulse"><span className="sr-only">Loading</span></div>
        : <p className="font-display text-xl sm:text-3xl font-bold break-words">{n.toLocaleString()}</p>}
    </div>)}
  </div>;
}

export default function Assortment() {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [ids, setIds] = useState<number[]>([]);
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<Report>();
  const [summary, setSummary] = useState<Summary>();
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);
  const dimension = filters.dimension || "category";
  const days = filters.days || "28";
  const params = new URLSearchParams({ ...filters, offset: String(offset) });
  ids.forEach(id => params.append("source_id", String(id)));
  const path = "/assortment?" + params.toString();

  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    setFailed(false);
    if (path === "/assortment?offset=0") {
      setSummary(undefined);
      // The summary is optional. Older APIs and slow responses must never block detail.
      api<Summary>("/assortment/summary", { signal: c.signal })
        .then(result => { if (!c.signal.aborted) setSummary(result); })
        .catch(() => {});
    }
    api<Report>(path, { signal: c.signal })
      .then(result => { if (!c.signal.aborted) setData(result); })
      .catch(() => { if (!c.signal.aborted) setFailed(true); })
      .finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [path, revision]);
  function filter(key: string, value: string) {
    setFilters(f => ({ ...f, [key]: value }));
    setOffset(0);
    setMore(false);
  }
  function reset() {
    setIds([]);
    setFilters({});
    setOffset(0);
    setMore(false);
  }
  const stores = data?.stores.filter(s => s.metrics) ?? [];
  const m = data?.metrics;
  const gaps = data?.mix.filter(r => r.label !== "Unknown" && r.count > 0 &&
    stores.some(s => s.metrics!.styles && !r.stores[s.id])) ?? [];

  return <div className="min-w-0 space-y-6">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="font-display text-4xl font-bold">Assortment</h1>
        <p className={"mt-2 " + hint}>Compare range, price position and newly observed styles across watched stores.</p>
      </div>
      <Link href="/markdowns" className="btn">Markdown attributes →</Link>
    </header>
    {failed && <p role="alert">Unable to load assortment. <button className="underline" onClick={() => setRevision(n => n + 1)}>Retry</button></p>}
    {loading && <p role="status" className={hint}>{data ? "Updating assortment…" :
      summary?.as_of ? `Snapshot · ${summary.as_of} UTC · ${summary.stores} of ${summary.watched} stores. Loading colors, history and style evidence…` :
      "Loading the latest complete store collections…"}</p>}
    {!data && loading && <>
      <Totals counts={summary} />
      <div aria-hidden="true" className="card p-5 space-y-5 motion-safe:animate-pulse">
        <div className="h-6 w-40 bg-ink/10 rounded" />
        {[0, 1, 2, 3].map(i => <div key={i} className="flex justify-between gap-4">
          <div className="h-4 w-1/3 rounded bg-ink/10" />
          <div className="h-4 w-1/2 rounded bg-ink/5" />
        </div>)}
      </div>
    </>}
    {!data && failed && summary?.as_of && <p className={hint}>Snapshot · {summary.as_of} UTC · {summary.styles.toLocaleString()} styles across {summary.stores} stores. Detailed analysis unavailable.</p>}
    {data?.as_of && m && !failed && <div aria-busy={loading} className={loading ? "opacity-50" : ""}><Totals counts={m} /></div>}
    {data && !data.stores.length && <p className="card p-5">Add stores to an active <Link className="underline" href="/watchlists">watchlist</Link> to compare ranges.</p>}
    {data && !!data.stores.length && <>
      <section className="card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className={title}>{data.as_of ? "Snapshot · " + data.as_of + " UTC" : "Store coverage"}</h2>
          <button className="text-sm underline" onClick={reset}>Reset all filters</button>
        </div>
        <details>
          <summary className="cursor-pointer text-sm font-semibold">
            {ids.length || data.stores.length} selected · {stores.length} in view · {data.matched} on both dates
          </summary>
          <p className={hint}>Select stores to compare. Leaving all unchecked includes every watched store. Only stores complete on the newest selected date enter the snapshot.</p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {data.stores.map(s => <label key={s.id} className="flex gap-2 items-start text-sm break-all">
              <input type="checkbox" className="mt-1" checked={ids.includes(s.id)}
                onChange={e => { setIds(e.target.checked ? [...ids, s.id] : ids.filter(id => id !== s.id)); setOffset(0); }} />
              <span>{name(s)}<br />{s.latest || "No complete date"} {s.stale && "· stale"} {s.matched && "· both dates"}
                {s.complete_days && <><br />{s.complete_days} complete dates in 118 days</>}
              </span>
            </label>)}
          </div>
        </details>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {dimensions.map(k => <Select key={k} label={k} value={filters[k] || ""} choices={data.options[k]} change={v => filter(k, v)} />)}
          <Select label="Market · currency" choices={data.stores.flatMap(s => s.scope ? [s.scope] : [])}
            value={filters.scope || ""} change={v => filter("scope", v)} />
          <Select label="Lookback (days)" all={false} choices={["7", "14", "28", "60", "89"]}
            value={days} change={v => filter("days", v)} />
        </div>
      </section>
      {!data.as_of && <p className="card p-5">No complete collection for these stores yet. Check <Link className="underline" href="/watchlists">Watchlists</Link> for coverage.</p>}
    </>}
    {data?.as_of && m && !failed && <div aria-busy={loading} className={loading ? "space-y-6 opacity-50" : "space-y-6"}>
      {!m.styles && <p role="status">No current styles match. Adjust the filters or check missing styles below.</p>}
      <section className="card p-5 space-y-3">
        <h2 className={title}>Store comparison</h2>
        <p className={hint}>One style per source product ID, including unavailable listings. Colors count once per style across sizes. Depth counts listed variants, regardless of stock.</p>
        <div className="overflow-x-auto" tabIndex={0}>
          <table className={table} aria-label="Store ranges">
            <thead><tr>{["Store", "Styles", "Categories", "Colors", "Variants / style", "New", "Market", "Priced", "Median"].map(h => <th key={h}>{h}</th>)}</tr></thead>
            <tbody>{stores.map(s => {
              const n = s.metrics!;
              return <tr key={s.id}><td>{name(s)}{s.stale && " · stale"}</td><td>{n.styles}</td><td>{n.categories}</td><td>{n.colors}</td>
                <td>{n.styles ? (n.variants / n.styles).toFixed(1) : "—"}</td><td>{n.new}</td><td>{s.scope || "Unverified"}</td>
                <td>{n.eligible}</td><td>{s.prices && s.scope ? money(s.prices.median, s.scope) : "—"}</td></tr>;
            })}</tbody>
          </table>
        </div>
      </section>
      <section className="card p-5 space-y-3">
        <div className="flex flex-wrap justify-between items-center gap-2">
          <h2 className={title}>Mix and gaps</h2>
          <Select label="Group by" choices={dimensions} value={dimension} all={false} change={v => filter("dimension", v)} />
        </div>
        <p className={hint}>Share uses all {m.styles} current styles. {dimension === "color" && "Styles can have multiple colors, so shares can exceed 100% in total."}
          {data.since ? ` Change compares ${data.matched} matched stores from ${data.since} (${data.previous} styles) to ${data.as_of} (${data.current_matched} styles), in percentage points.`
            : " Change needs two complete dates inside the lookback."} Select a value to filter the page.</p>
        {gaps.length > 0 && <p className="rounded-lg bg-paper p-3 text-sm">
          {gaps.length} values appear in some populated ranges and are absent in others. For example, {gaps[0].label} is absent at {stores.filter(s => s.metrics!.styles && !gaps[0].stores[s.id]).map(name).join(", ")}. Check classification coverage before inferring a range gap. This does not establish demand.
        </p>}
        <div className="overflow-x-auto" tabIndex={0}>
          <table className={table} aria-label="Assortment mix and matched share change">
            <thead><tr><th className="capitalize">{dimension}</th><th>Styles</th><th>Share</th><th>Matched then → now</th><th>Change</th>
              {stores.map(s => <th key={s.id}>{name(s)}</th>)}</tr></thead>
            <tbody>{data.mix.slice(0, more ? undefined : 12).map(r =>
              <tr key={r.label}>
                <td><button className="text-accent hover:underline" onClick={() => filter(dimension, r.label)}>{r.label}</button></td>
                <td>{r.count}</td>
                <td><span className="inline-block w-16 mr-2 h-2 bg-paper rounded overflow-hidden"><span className="block h-full bg-accent" style={{width: share(r.count, m.styles)}} /></span>{share(r.count, m.styles)}</td>
                <td>{data.since ? `${r.previous} → ${r.paired}` : "—"}</td>
                <td>{r.delta === null ? "—" : (r.delta > 0 ? "+" : "") + r.delta + " pp"}</td>
                {stores.map(s => <td key={s.id}>{r.stores[s.id]}</td>)}
              </tr>)}</tbody>
          </table>
        </div>
        {data.mix.length > 12 && <button className="btn" onClick={() => setMore(!more)}>{more ? "Show fewer" : "Show all " + data.mix.length}</button>}
        <p className={hint}>Both dates use current product metadata and text rules based on Shopify Product Taxonomy and Fashionpedia. Variant colors take precedence over inferred color. A color filter selects whole styles, including their other variants.</p>
      </section>
      <section className="card p-5 space-y-3">
        <h2 className={title}>Price positioning</h2>
        <p className={hint}>{m.eligible} of {m.styles} styles priced. Each contributes its lowest available positive price. Excludes stale collections, unverified markets and currencies, and styles without eligible offers.</p>
        {data.prices.length ? <div className="overflow-x-auto" tabIndex={0}>
          <table className={table} aria-label="Price distribution by market and currency">
            <thead><tr><th>Market</th><th>Styles</th><th>Entry</th><th>25th</th><th>Median</th><th>75th</th><th>Highest</th></tr></thead>
            <tbody>{data.prices.map(r => <tr key={r.scope}><td>{r.scope}</td><td>{r.count}</td>
              {[r.min, r.q1, r.median, r.q3, r.max].map((n, i) => <td key={i}>{money(n, r.scope)}</td>)}</tr>)}</tbody>
          </table>
        </div> : <p>No comparable offers in this selection.</p>}
      </section>
      <section className="card p-5 space-y-3">
        <h2 className={title}>Newness and full-price persistence</h2>
        <p className={hint}>Of {m.styles} current styles, {m.new} were first observed in the last {days} days after 28 consecutive complete baseline dates and seen again. {m.pending} await a repeat and {m.baseline} lack baseline coverage. First observation cannot establish launch.</p>
        <p className={hint}>{m.returning} returned after absence on a complete date. {data.missing} previously seen in the lookback are missing now. Absence does not establish discontinuation. A changed product ID can hide a relist.</p>
        <div className="overflow-x-auto" tabIndex={0}>
          <table className={table} aria-label="Newness and cut timing by category">
            <thead><tr><th>Category</th><th>Styles</th><th>Confirmed new</th><th>Observed cuts</th><th>Median to cut</th><th>Censored</th><th>Held 7 days</th></tr></thead>
            <tbody>{[...data.by_category, { ...m, category: "All styles" }].map((r, i) =>
              <tr key={i}><td>{r.category}</td><td>{r.styles}</td><td>{r.new} · {share(r.new, r.styles)}</td><td>{r.cuts}</td>
                <td>{r.median_cut === null ? "—" : r.median_cut + "d"}</td><td>{r.censored}</td><td>{r.held} / {r.assessed}</td></tr>)}</tbody>
          </table>
        </div>
        <p className={hint}>Timing excludes {m.discounted} discounted at entry, {m.unknown} with unknown reference price and {m.unmeasured} without usable entry evidence. The median includes only observed cuts. Seven-day persistence includes styles followed through day seven or cut by then.</p>
        <details className={hint}>
          <summary className="cursor-pointer font-semibold">How follow-up works</summary>
          <p className="mt-2">From first complete sighting, we track the lowest-ID eligible variant with a positive reference price and no advertised sale at entry. The first day-over-day selling price fall is a cut, which may be repricing. Follow-up is censored at the last supported date if no cut occurs, collection or reference evidence lapses, the selected variant changes, or a sale appears without an observed cut. Current market and currency settings apply throughout.</p>
          <p className="mt-2">Sightings, returns and color history cover up to 90 days of complete snapshots. Older products show a minimum age and are excluded from timing. Current styles form the cohort, so missing styles can bias results. Small samples may be unstable.</p>
        </details>
      </section>
      <section className="card p-5 space-y-4">
        <h2 className={title}>Style evidence · {data.total}</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <Select label="Style status (list only)" choices={statuses} value={filters.status || ""} change={v => filter("status", v)} />
          <Select label="Price history (list only)" choices={timing} value={filters.timing || ""} change={v => filter("timing", v)} />
        </div>
        <p className={hint}>The default list includes current styles. Choose missing to inspect earlier sightings. Product links open the latest available details.</p>
        <ul className="divide-y divide-ink/10">{data.items.map(row =>
          <Evidence key={row.id} row={row} store={stores.find(s => s.id === row.source_id)!} />)}</ul>
        {!data.items.length && <p>No styles match these filters.</p>}
        {data.total > pageSize && <div className="flex items-center gap-3 flex-wrap">
          <button className="btn disabled:opacity-40" disabled={!offset} onClick={() => setOffset(offset - pageSize)}>Previous</button>
          <span>{offset + 1}–{offset + data.items.length} of {data.total}</span>
          <button className="btn disabled:opacity-40" disabled={offset + pageSize >= data.total} onClick={() => setOffset(offset + pageSize)}>Next</button>
        </div>}
      </section>
    </div>}
  </div>;
}
