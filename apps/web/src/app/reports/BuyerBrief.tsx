"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useApi } from "@/lib/useApi";
import { formatDate } from "@/lib/signals";

type Point = {
  date: string; price: string; compare_at: string | null; available: boolean;
  snapshot_id: number; run_id: number;
};
type Review = {
  product_id: number; title: string; source: string; url: string | null; market: string; currency: string;
  variant_id: number; sku: string | null; size: string | null; color: string | null;
  excluded_variants: number; days: number; weekly: boolean; path: Point[]; drop_pct: string; reason: string; next_check: string;
};
type Store = {
  name: string; url: string; latest: string | null; status: string; drops: number;
  weekly_variants: number; short_variants: number; excluded_variants: number;
};
const states = {
  review: "Price drops to investigate",
  short_history: "Only shorter price drops to review",
  no_action: "No eligible weekly price drops",
  insufficient_history: "Not enough evidence for a weekly comparison",
  evidence_changed: "Evidence changed during verification. Refresh the brief before acting.",
};
type Brief = {
  panel: "pilot" | "watched"; state: keyof typeof states; stores: Store[]; missing_pilot: string[]; outside_panel: number;
  weekly_drops: number; short_drops: number; omitted: number; items: Review[];
};

function ReviewItem({ item }: { item: Review }) {
  const first = item.path[0], last = item.path[item.path.length - 1];
  const variant = [item.color, item.size, item.sku].filter(Boolean).join(" · ");
  return <article className="space-y-3 py-5 break-words">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <p className="text-xs text-ink/75">{item.source.replace("https://", "")} · {item.market}</p>
        <h3 className="font-semibold">{item.title}</h3>
      </div>
      <span className="chip font-semibold">{item.weekly ? "Weekly" : item.days + "-day"} drop · {item.drop_pct}%</span>
    </div>
    <div className="flex flex-wrap gap-x-6 gap-y-2">
      {[first, last].map(point => <div key={point.date}>
        <p className="text-xs text-ink/75">{formatDate(point.date)}</p>
        <strong>{item.currency} {point.price}</strong> · {point.available ? "In stock" : "Unavailable"}
      </div>)}
    </div>
    <p>Variant #{item.variant_id}{variant && " · " + variant}</p>
    {item.excluded_variants > 0 && <p className="text-xs text-ink/70">Variants excluded for gaps, invalid prices or unavailable stock · {item.excluded_variants}</p>}
    <p>{item.reason} {item.next_check}</p>
    <p className="text-xs text-ink/70">{last.compare_at == null ? "Advertised discount unknown" :
      Number(last.compare_at) > Number(last.price) ? "Advertised comparison price " + item.currency + " " + last.compare_at :
      "No advertised discount shown"}. Promotion terms are unverified.</p>
    <details>
      <summary className="cursor-pointer py-3 font-semibold">Daily price evidence</summary>
      <ul className="mt-2 divide-y divide-ink/10">
        {item.path.map(p => <li key={p.snapshot_id} className="py-2 flex flex-wrap justify-between gap-1">
          <span>{formatDate(p.date)} · {item.currency} {p.price} · {p.available ? "In stock" : "Unavailable"}</span>
          <span className="text-xs text-ink/75">Run #{p.run_id} · Snapshot #{p.snapshot_id}</span>
        </li>)}
      </ul>
    </details>
    <div className="flex flex-wrap gap-x-4 font-semibold text-accent [&>*]:py-3">
      <Link href={"/product/" + item.product_id}>Product history</Link>
      <Link href={"/matches?product_id=" + item.product_id}>Compare styles</Link>
      {item.url && <a href={item.url} target="_blank" rel="noopener noreferrer">Store listing ↗</a>}
    </div>
  </article>;
}

const panels = { pilot: "Five pilot stores", watched: "All watched stores" } as const;

function Outcome({ data }: { data: Brief }) {
  const changed = data.state === "evidence_changed";
  const needsCollection = data.stores.some(s => ["No complete observation", "Stale observation"].includes(s.status));
  const needsHistory = data.stores.some(s => ["Short history only", "Insufficient history"].includes(s.status));
  const blockers = new Map<string, number>();
  for (const { status } of data.stores) {
    if (status !== "Weekly evidence") blockers.set(status, (blockers.get(status) ?? 0) + 1);
  }
  return <div className="rounded-lg border border-ink/10 bg-paper p-4 space-y-2">
    <div role="status">
      <h3 className="font-display text-xl font-bold">{states[data.state]}</h3>
      <p className="mt-1 font-semibold">
        {data.stores.length} {data.stores.length === 1 ? "store" : "stores"} · US / USD
        {!changed && data.state !== "insufficient_history" && <> · {data.weekly_drops} weekly · {data.short_drops} shorter · {data.items.length} shown</>}
        {!!data.omitted && !changed && <> · {data.omitted} beyond the five-item limit</>}
      </p>
    </div>
    {!data.stores.length && <p>No stores in this group are on active watchlists.</p>}
    {!!blockers.size && <p className="text-amber-900">{Array.from(blockers, ([status, count]) => count + " × " + status).join(" · ")}</p>}
    {needsHistory && <p>Weekly comparisons need eight consecutive days of available prices. Another refresh today won’t add a day.</p>}
    {blockers.has("Unverified market") && <p>Confirm that unverified feeds represent US prices. Refreshing alone won’t verify the market.</p>}
    {data.outside_panel > 0 && <p>{data.outside_panel} watched {data.outside_panel === 1 ? "store" : "stores"} outside this group. Select All watched stores to include them.</p>}
    {!changed && (data.items.length
      ? <a href="#price-drops" className="inline-flex items-center min-h-11 font-bold text-accent">Review price drops ↓</a>
      : data.state === "no_action" && !blockers.size
        ? <Link className="inline-flex items-center min-h-11 font-bold text-accent" href="/signals">Check availability signals →</Link>
        : <Link className="inline-flex items-center min-h-11 font-bold text-accent" href="/watchlists">
            {needsCollection ? "Check collections in Watchlists" : "Review watchlists"} →
          </Link>)}
  </div>;
}

export default function BuyerBrief() {
  const [choice, setChoice] = useState<Brief["panel"] | null>(null);
  const panel = choice ?? "pilot";
  const { data: response, failed, reload } = useApi<Brief>("/reports/buyer-brief?panel=" + panel);
  const data = response?.panel === panel ? response : undefined;
  const switchToWatched = choice === null && data?.stores.length === 0 && data.outside_panel > 0;
  useEffect(() => {
    if (switchToWatched) setChoice(current => current ?? "watched");
  }, [switchToWatched]);

  return <section className="card p-4 sm:p-6 text-sm space-y-4 [overflow-wrap:anywhere]" aria-label="Weekly buyer brief">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="font-display text-2xl font-bold">Weekly buyer brief</h2>
      <div role="group" aria-label="Brief stores" className="grid grid-cols-2 rounded-lg border border-ink/20 p-1 w-full sm:w-auto">
        {(Object.keys(panels) as Brief["panel"][]).map(key =>
          <button key={key} aria-pressed={panel === key} onClick={() => setChoice(key)}
            className={`rounded-md min-h-11 px-2 sm:px-4 font-semibold focus-visible:outline-accent ${panel === key ? "bg-accent/15 text-accentDark" : "hover:bg-paper"}`}>
            {panels[key]}
          </button>)}
      </div>
    </div>
    {failed ? <p role="alert">Could not verify the brief. Try refreshing.</p> : !data || switchToWatched
      ? <p role="status">Checking daily prices…</p> : <Outcome data={data} />}
    <div className="flex flex-wrap items-center gap-3">
      <button className="btn min-h-11" onClick={reload} disabled={!failed && !data}>Refresh brief</button>
      <p className="text-ink/75">Uses saved prices. Collect new prices in Watchlists.</p>
    </div>
    {data && !switchToWatched && <>
      <details>
        <summary className="font-semibold cursor-pointer py-3">Coverage and exclusions · {data.stores.length} {data.stores.length === 1 ? "store" : "stores"}</summary>
        {data.missing_pilot.length > 0 && <p>Outside active watchlists or unrecognized domain · {data.missing_pilot.join(", ")}</p>}
        {!data.stores.length && !data.missing_pilot.length && <p>No stores to check in this group.</p>}
        <ul className="divide-y divide-ink/10">
          {data.stores.map(s => <li key={s.url} className="py-2">
            <strong>{s.url.replace("https://", "")}</strong> · {s.status}{s.latest && " · " + formatDate(s.latest)}
            {s.weekly_variants + s.short_variants + s.excluded_variants > 0 && <p className="text-xs text-ink/70">{s.weekly_variants} weekly variants · {s.short_variants} shorter · {s.excluded_variants} without a comparable pair · {s.drops} products with drops</p>}
          </li>)}
        </ul>
      </details>
      <details>
        <summary className="font-semibold cursor-pointer py-3">How the brief works</summary>
        <p>Only complete collections within 26 hours qualify. Unverified markets are excluded. Weekly drops require eight consecutive dates with positive prices for the same available variant. Gaps, invalid prices and unavailable stock end a streak. Short histories cover one to six days.</p>
        <p className="mt-2">Each product appears once. Weekly drops rank first, then shorter drops, largest percentage first. Verify current offer terms and variant labels before acting.</p>
      </details>
      {!!data.items.length && <div id="price-drops" tabIndex={-1} className="scroll-mt-24 divide-y divide-ink/10">{data.items.map(item => <ReviewItem key={item.product_id} item={item} />)}</div>}
    </>}
  </section>;
}
