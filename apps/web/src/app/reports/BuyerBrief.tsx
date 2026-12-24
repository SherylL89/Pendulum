"use client";

import Link from "next/link";
import { useState } from "react";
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
  short_history: "Insufficient weekly history for these drops. Shorter changes are shown separately.",
  no_action: "No action on weekly evidence. No eligible weekly price drops were observed.",
  insufficient_history: "Insufficient history or coverage to assess weekly changes.",
  evidence_changed: "Evidence changed during verification. Refresh the brief before acting.",
};
type Brief = {
  state: keyof typeof states; stores: Store[]; missing_pilot: string[]; outside_panel: number;
  weekly_drops: number; short_drops: number; omitted: number; items: Review[];
};

function ReviewItem({ item }: { item: Review }) {
  const first = item.path[0], last = item.path[item.path.length - 1];
  const variant = [item.color, item.size, item.sku].filter(Boolean).join(" · ");
  return <article className="space-y-3 py-5 break-words">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <p className="text-xs text-ink/60">{item.source.replace("https://", "")} · {item.market}</p>
        <h3 className="font-semibold">{item.title}</h3>
      </div>
      <span className="chip font-semibold">{item.weekly ? "Weekly" : item.days + "-day"} drop · {item.drop_pct}%</span>
    </div>
    <div className="flex flex-wrap gap-x-6 gap-y-2">
      {[first, last].map(point => <div key={point.date}>
        <p className="text-xs text-ink/60">{formatDate(point.date)}</p>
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
      <summary className="cursor-pointer font-semibold">Daily price evidence</summary>
      <ul className="mt-2 divide-y divide-ink/10">
        {item.path.map(p => <li key={p.snapshot_id} className="py-2 flex flex-wrap justify-between gap-1">
          <span>{formatDate(p.date)} · {item.currency} {p.price} · {p.available ? "In stock" : "Unavailable"}</span>
          <span className="text-xs text-ink/60">Run #{p.run_id} · Snapshot #{p.snapshot_id}</span>
        </li>)}
      </ul>
    </details>
    <div className="flex flex-wrap gap-4 font-semibold text-accent">
      <Link href={"/product/" + item.product_id}>Product history</Link>
      <Link href={"/matches?product_id=" + item.product_id}>Compare styles</Link>
      {item.url && <a href={item.url} target="_blank" rel="noopener noreferrer">Store listing ↗</a>}
    </div>
  </article>;
}

export default function BuyerBrief() {
  const [panel, setPanel] = useState("pilot");
  const { data, failed, reload } = useApi<Brief>("/reports/buyer-brief?panel=" + panel);
  return <section className="card p-4 sm:p-6 text-sm space-y-4" aria-label="Weekly buyer brief">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="font-display text-2xl font-bold">Weekly buyer brief</h2>
      <div className="flex flex-wrap gap-2">
        <select className="rounded-lg border bg-white p-2" value={panel} aria-label="Brief stores"
          onChange={event => setPanel(event.target.value)}>
          <option value="pilot">Five pilot stores</option>
          <option value="watched">All watched stores</option>
        </select>
        <button className="btn" onClick={reload}>Refresh brief</button>
      </div>
    </div>
    <p className="text-ink/70">US · USD. Unverified markets are excluded. The same available variant must have positive prices on eight consecutive dates for a weekly drop. Each product appears once. Weekly drops rank first, then shorter drops, largest percentage first.</p>
    {failed ? <p role="alert">Could not verify the brief. Try refreshing.</p> : !data ? <p role="status">Checking daily prices…</p> : <>
      <div role="status" className="rounded-lg bg-paper p-4">
        <p className="font-semibold">{states[data.state]}</p>
        {data.state !== "evidence_changed" && data.state !== "insufficient_history" && <p className="mt-1">{data.weekly_drops} weekly · {data.short_drops} shorter · {data.items.length} shown · {data.omitted} beyond the five-item limit</p>}
      </div>
      {data.stores.some(s => s.status === "Unverified market") &&
        <p>Stores marked “Unverified market” need confirmation that the feed represents US prices. Refreshing the store alone won’t resolve this.</p>}
      {data.missing_pilot.length > 0 && <p>Outside active watchlists or unrecognized domain · {data.missing_pilot.join(", ")}</p>}
      {data.outside_panel > 0 && <p>{data.outside_panel} watched stores outside this panel. Select All watched stores to include them.</p>}
      <details className="break-words" open={!data.items.length}>
        <summary className="font-semibold cursor-pointer">Coverage and exclusions · {data.stores.length} stores</summary>
        <p className="my-2 text-ink/70">Complete collections within 26 hours only. Gaps, unavailable stock and invalid prices end a variant’s continuous history. Short histories cover one to six days.</p>
        <ul className="divide-y divide-ink/10">
          {data.stores.map(s => <li key={s.url} className="py-2">
            <strong>{s.url.replace("https://", "")}</strong> · {s.status}{s.latest && " · " + formatDate(s.latest)}
            {s.weekly_variants + s.short_variants + s.excluded_variants > 0 && <p className="text-xs text-ink/70">{s.weekly_variants} weekly variants · {s.short_variants} shorter · {s.excluded_variants} without a comparable pair · {s.drops} products with drops</p>}
          </li>)}
        </ul>
      </details>
      <div className="divide-y divide-ink/10">{data.items.map(item => <ReviewItem key={item.product_id} item={item} />)}</div>
    </>}
    <p className="text-xs text-ink/60">Refresh brief recalculates from saved prices. To collect new prices, use Watchlists → Refresh data. Verify current offer terms and variant labels before acting.</p>
  </section>;
}
