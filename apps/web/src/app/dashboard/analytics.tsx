"use client";

import Link from "next/link";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { type ProductT } from "@/lib/api";
import { formatPrice, TYPE_LABEL } from "@/lib/signals";
import { useApi } from "@/lib/useApi";
import { Price } from "@/components/Price";
import { ConfidenceChip } from "@/components/SignalEvidence";
import Swatch from "@/components/Swatch";

// Brand-led palette: indigo first, then complementary tones for multi-series charts.
const PALETTE = ["#4633E8", "#2DD4BF", "#FB7185", "#FBBF24", "#8B5CF6", "#64748B"];

const COLOR_HEX: Record<string, string> = {
  black: "#141414", white: "#f5f5f4", ivory: "#f6f1e7", "off white": "#f3efe6",
  beige: "#e3d5c0", brown: "#7c5b3f", tan: "#c39a6b", camel: "#c19a6b",
  red: "#c62828", burgundy: "#6d1f2d", pink: "#f2a2b8", orange: "#ef7c34",
  yellow: "#f2c94c", butter: "#f4e2a1", green: "#3f7d55", blue: "#3a6ea5",
  navy: "#1f2a44", purple: "#6b4bb3", grey: "#9aa0a6", gray: "#9aa0a6",
  silver: "#c7ccd1", gold: "#c9a227", metallic: "#b9bcc2", multi: "#8B5CF6",
};

const hexFor = (name: string) =>
  COLOR_HEX[name?.toLowerCase()] ??
  COLOR_HEX[Object.keys(COLOR_HEX).find((k) => name?.toLowerCase().includes(k)) ?? ""] ??
  "#cbd5e1";

type Share = { name: string; count: number; pct: number; change?: number | null };
type Box = { scope: string; brand: string; currency: string | null; count: number; min: number; q1: number; median: number; q3: number; max: number };
type Analytics = {
  total: number; assortment: Share[]; colors: Share[]; sizes: Share[]; materials: Share[];
  styles: Share[]; prints: Share[]; price_range: Box[]; promotion: { tier: string; count: number; pct: number }[];
  in_demand: ProductT[]; enriched_pct: number;
};

export default function DashboardAnalytics({ category }: { category?: string }) {
  const { data: d, failed } = useApi<Analytics>(
    `/dashboard/analytics${category ? `?category=${encodeURIComponent(category)}` : ""}`);

  if (failed) return <Empty msg="Unable to load analytics." />;
  if (!d) return <SkeletonGrid />;
  if (!d.total) return <Empty msg="No products yet. Check back after the next successful collection." />;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card title="Product Assortment" hint="Share of products by category">
          <Assortment rows={d.assortment} />
        </Card>
        <Card title="Color" hint="Share of products by color">
          <Colors rows={d.colors} />
        </Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Top Style">
          <Bars rows={d.styles} />
        </Card>
        <Card title="Top Material">
          <RankedList rows={d.materials} />
        </Card>
        <Card title="Top Prints">
          <RankedList rows={d.prints} />
        </Card>
      </div>

      <Card title="Products in demand" hint="Inferred from sizes selling out and coming back. Not sales data.">
        <InDemand rows={d.in_demand} />
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Top Size">
          <SharePie rows={d.sizes} />
        </Card>
        <Card title="Price Range" hint="Price distribution by brand">
          <BoxPlot rows={d.price_range} />
        </Card>
        <Card title="Promotion" hint="Advertised discounts as a share of eligible products">
          <Promotion rows={d.promotion} />
        </Card>
      </div>

      {d.enriched_pct < 100 && (
        <p className="text-xs text-ink/40">
          {d.enriched_pct}% of products are classified by AI. The rest use keyword rules, which are less precise.
        </p>
      )}
    </div>
  );
}

/* ---------- shell ---------- */

function Card({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="card p-5">
      <div className="flex items-baseline justify-between mb-4 gap-3">
        <h3 className="font-semibold">{title}</h3>
        {hint && <span className="text-[11px] text-ink/40 text-right leading-tight">{hint}</span>}
      </div>
      {children}
    </section>
  );
}

const Empty = ({ msg }: { msg: string }) => (
  <div className="card p-10 text-center text-ink/50 text-sm">{msg}</div>
);

const SkeletonGrid = () => (
  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
    {[0, 1].map((i) => (
      <div key={i} className="card p-5 h-64 animate-pulse">
        <div className="h-4 w-32 bg-ink/10 rounded mb-4" />
        <div className="h-40 bg-ink/5 rounded" />
      </div>
    ))}
  </div>
);

const NoData = () => <p className="text-sm text-ink/40 py-8 text-center">Not enough data yet</p>;

/* ---------- widgets ---------- */

function Assortment({ rows }: { rows: Share[] }) {
  if (!rows.length) return <NoData />;
  return (
    <div className="flex items-center gap-4">
      <div className="w-40 h-40 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie data={rows} dataKey="pct" nameKey="name" innerRadius={0} outerRadius={76} stroke="none">
              {rows.map((_, i) => (<Cell key={i} fill={PALETTE[i % PALETTE.length]} />))}
            </Pie>
            <Tooltip formatter={(v: number) => `${v}%`} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="flex-1 space-y-1.5 min-w-0">
        {rows.map((r, i) => (
          <li key={r.name} className="flex items-center gap-2 text-sm">
            <span className="h-2.5 w-2.5 rounded-sm shrink-0" style={{ background: PALETTE[i % PALETTE.length] }} />
            <span className="truncate flex-1">{r.name}</span>
            <span className="font-semibold tabular-nums">{r.pct}%</span>
            {r.change != null && (
              <span className={`text-xs tabular-nums w-14 text-right ${r.change >= 0 ? "delta-up" : "delta-down"}`}>
                {r.change >= 0 ? "↑" : "↓"} {Math.abs(r.change)}%
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Colors({ rows }: { rows: Share[] }) {
  if (!rows.length) return <NoData />;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-y-2 gap-x-4">
        {rows.map((r) => (
          <div key={r.name} className="flex items-center gap-2 text-sm">
            <span className="h-4 w-4 rounded border border-ink/15 shrink-0" style={{ background: hexFor(r.name) }} />
            <span className="truncate">{r.name}</span>
            <span className="ml-auto font-semibold tabular-nums">{r.pct}%</span>
          </div>
        ))}
      </div>
      <div className="flex h-8 rounded-lg overflow-hidden border border-ink/10">
        {rows.map((r) => (
          <div key={r.name} title={`${r.name} ${r.pct}%`} style={{ width: `${r.pct}%`, background: hexFor(r.name) }} />
        ))}
      </div>
    </div>
  );
}

function Bars({ rows }: { rows: Share[] }) {
  if (!rows.length) return <NoData />;
  const max = Math.max(...rows.map((r) => r.pct), 1);
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.name}>
          <div className="flex justify-between text-sm mb-1">
            <span className="truncate pr-2">{r.name}</span>
            <span className="font-semibold tabular-nums">{r.pct}%</span>
          </div>
          <div className="h-2 rounded-full bg-ink/8 overflow-hidden">
            <div className="h-full rounded-full bg-accent" style={{ width: `${(r.pct / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function RankedList({ rows }: { rows: Share[] }) {
  if (!rows.length) return <NoData />;
  return (
    <ul className="space-y-3">
      {rows.map((r, i) => (
        <li key={r.name} className="flex items-center gap-3 text-sm">
          <span className="text-ink/30 font-semibold w-5 tabular-nums">{i + 1}</span>
          <span className="truncate flex-1">{r.name}</span>
          <span className="font-semibold tabular-nums">{r.pct}%</span>
          {r.change != null && (
            <span className={`text-xs tabular-nums w-14 text-right ${r.change >= 0 ? "delta-up" : "delta-down"}`}>
              {r.change >= 0 ? "↑" : "↓"} {Math.abs(r.change)}%
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

function InDemand({ rows }: { rows: ProductT[] }) {
  if (!rows.length) return <p className="text-sm text-ink/60 py-8 text-center">No demand signals in the last 14 days</p>;
  return (
    <div className="flex gap-4 overflow-x-auto pb-2 -mx-1 px-1">
      {rows.map((p) => (
        <Link key={p.id} href={`/product/${p.id}`} className="w-44 shrink-0 group">
          <Swatch hue={(p.id * 47) % 360} src={p.image_url} className="aspect-[4/5] w-full" />
          <div className="mt-2 text-sm font-medium leading-snug line-clamp-2 group-hover:underline">{p.name}</div>
          <div className="text-xs text-ink/60">{p.brand}</div>
          <div className="text-sm font-semibold mt-0.5"><Price product={p} /></div>
          {p.signal && (
            <div className="mt-1 flex items-center gap-2 text-xs">
              {TYPE_LABEL[p.signal.signal_type]} <ConfidenceChip value={p.signal.confidence} />
            </div>
          )}
        </Link>
      ))}
    </div>
  );
}

function SharePie({ rows }: { rows: Share[] }) {
  if (!rows.length) return <NoData />;
  return (
    <div className="flex items-center gap-4">
      <div className="w-28 h-28 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie data={rows} dataKey="pct" nameKey="name" outerRadius={54} stroke="none">
              {rows.map((_, i) => (<Cell key={i} fill={PALETTE[i % PALETTE.length]} />))}
            </Pie>
            <Tooltip formatter={(v: number) => `${v}%`} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="flex-1 space-y-1 text-sm min-w-0">
        {rows.slice(0, 6).map((r, i) => (
          <li key={r.name} className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-sm shrink-0" style={{ background: PALETTE[i % PALETTE.length] }} />
            <span className="truncate flex-1">{r.name}</span>
            <span className="font-semibold tabular-nums">{r.pct}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Box plot — Recharts has no native box, so this maps the five-number summary to a scaled row. */
function BoxPlot({ rows }: { rows: Box[] }) {
  if (!rows.length) return <NoData />;
  // Prices in different currencies cannot share a scale.
  const groups = new Map(rows.map(r => [r.currency + "/" + r.scope, r]));
  return (
    <div className="space-y-6">
      {Array.from(groups, ([key, group]) => <div key={key}>
        <p className="mb-2 text-xs">{group.currency} · {group.scope.replace("https://", "")}</p>
        <BoxScale rows={rows.filter(r => r.currency === group.currency && r.scope === group.scope)} currency={group.currency} />
      </div>)}
    </div>
  );
}

function BoxScale({ rows, currency }: { rows: Box[]; currency: string | null }) {
  const lo = Math.min(...rows.map((r) => r.min));
  const hi = Math.max(...rows.map((r) => r.max));
  const span = hi - lo || 1;
  const pos = (v: number) => ((v - lo) / span) * 100;

  return (
    <div className="space-y-4">
      {rows.map((r) => (
        <div key={`${r.brand}-${r.currency}`}>
          <div className="flex justify-between text-xs mb-1.5">
            <span className="font-medium truncate pr-2">{r.brand}</span>
            <span className="text-ink/40 tabular-nums">median {formatPrice(r.median, r.currency)}</span>
          </div>
          <div className="relative h-6">
            {/* whisker */}
            <div className="absolute top-1/2 h-px bg-ink/25"
              style={{ left: `${pos(r.min)}%`, width: `${pos(r.max) - pos(r.min)}%` }} />
            {/* interquartile box */}
            <div className="absolute top-1/2 -translate-y-1/2 h-4 rounded bg-accent/25 border border-accent/50"
              style={{ left: `${pos(r.q1)}%`, width: `${Math.max(pos(r.q3) - pos(r.q1), 1)}%` }} />
            {/* median */}
            <div className="absolute top-1/2 -translate-y-1/2 w-0.5 h-4 bg-accent" style={{ left: `${pos(r.median)}%` }} />
          </div>
        </div>
      ))}
      <div className="flex justify-between text-[11px] text-ink/40 tabular-nums pt-1 border-t border-ink/5">
        <span>{formatPrice(lo, currency)}</span>
        <span>{formatPrice(hi, currency)}</span>
      </div>
    </div>
  );
}

function Promotion({ rows }: { rows: { tier: string; count: number; pct: number }[] }) {
  const active = rows.filter((r) => r.count > 0);
  if (!active.length) return <NoData />;
  return (
    <div className="flex items-center gap-4">
      <div className="w-28 h-28 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie data={active} dataKey="pct" nameKey="tier" outerRadius={54} stroke="none">
              {active.map((_, i) => (<Cell key={i} fill={PALETTE[i % PALETTE.length]} />))}
            </Pie>
            <Tooltip formatter={(v: number) => `${v}%`} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="flex-1 space-y-1 text-sm min-w-0">
        {rows.map((r, i) => (
          <li key={r.tier} className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-sm shrink-0" style={{ background: PALETTE[i % PALETTE.length] }} />
            <span className="truncate flex-1">{r.tier}</span>
            <span className="font-semibold tabular-nums">{r.pct}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
