"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ProductT, Tracking } from "@/lib/api";
import { useFirstTotals } from "@/lib/useFirstTotals";
import { useApi } from "@/lib/useApi";
import { Advertised } from "@/components/Price";
import Swatch from "@/components/Swatch";
import { formatDate, formatPrice } from "@/lib/signals";

// ─── API types ───────────────────────────────────────────────────────────────

type Tier = { tier: string; count: number; pct: number };

type Advertised = {
  count: number;
  penetration_pct: number;
  avg_discount_pct: number | null;
  by_tier: Tier[];
  note: string;
};

type PriceDrops = {
  comparable: number;
  count: number;
  penetration_pct: number;
  avg_drop_pct: number | null;
  note: string;
};

type DayOneSale = {
  new_products: number;
  with_discount: number;
  penetration_pct: number;
  note: string;
};

type CurrencyRow = {
  scope: string;
  currency: string;
  total: number;
  discounted: number;
  discounted_pct: number;
  avg_discount_pct: number | null;
  min?: number;
  q1?: number;
  median?: number;
  q3?: number;
  max?: number;
};

type CategoryRow = {
  category: string;
  total: number;
  discounted: number;
  discounted_pct: number;
  avg_discount_pct: number | null;
  comparable: number;
  price_drops: number;
  price_drop_pct: number | null;
};

type StoreRow = {
  missing_compare: number;
  source_id: number;
  url: string;
  currency: string | null;
  total: number;
  discounted: number;
  discounted_pct: number;
  avg_discount_pct: number | null;
  comparable: number;
  price_drops: number;
  price_drop_pct: number | null;
  complete_runs: number;
};

type MarkdownSummary = {
  missing_compare: number;
  all_listings: number;
  raw_advertised: number;
  tracking: Tracking & { complete_sources: number; stale_sources: number; as_of: string | null; since: string | null };
  lookback_days: number;
  total: number;
  advertised: Advertised;
  price_drops: PriceDrops;
  day_one_sale: DayOneSale;
  by_currency: CurrencyRow[];
  by_category: CategoryRow[];
  by_store: StoreRow[];
  filters: {
    categories: string[];
    sources: { id: number; url: string; currency: string | null }[];
  };
};

type ProductList = {
  tracking: Tracking;
  total: number;
  items: ProductT[];
};

// ─── attribute breakdown types ────────────────────────────────────────────────

type AttributeRow = {
  value: string;
  count: number;
  advertised: number;
  advertised_pct: number;
  avg_discount_pct: number | null;
  median_eligible_price: number | null;
  currency: string | null;
  currencies: string[];
  missing_compare: number;
  small_sample: boolean;
};

type AttributeBreakdown = {
  attribute: string;
  tracking: Tracking;
  lookback_days: number;
  total_eligible: number;
  classified: number;
  coverage_pct: number;
  attribute_covered: number;
  attribute_coverage_pct: number;
  attribute_missing: number;
  unclassified: number;
  note: string;
  rows: AttributeRow[];
};

// ─── constants ───────────────────────────────────────────────────────────────

const PALETTE = ["#4633E8", "#2DD4BF", "#FB7185", "#FBBF24", "#8B5CF6", "#64748B"];

const RANGES = [
  { label: "1 week", days: 7 },
  { label: "2 weeks", days: 14 },
  { label: "1 month", days: 30 },
  { label: "3 months", days: 90 },
  { label: "6 months", days: 182 },
];

const SORTS = [
  { key: "discount", label: "Highest discount" },
  { key: "drop", label: "Biggest price drop" },
  { key: "demand", label: "Most in demand" },
];

const ATTRIBUTE_DIMS = [
  { key: "Kind", label: "Garment type" },
  { key: "Length", label: "Length" },
  { key: "Fit", label: "Fit" },
  { key: "Material", label: "Material" },
  { key: "Color", label: "Color" },
  { key: "Neck", label: "Neckline" },
  { key: "Sleeve", label: "Sleeve" },
  { key: "Pattern", label: "Pattern" },
  { key: "Detail", label: "Design detail" },
  { key: "Style", label: "Style" },
];

// Garment types that the kind_filter dropdown offers
const GARMENT_KINDS = [
  "Dress", "Skirt", "Jeans", "Joggers", "Leggings", "Trousers", "Shorts",
  "Blouse", "Cardigan", "Hoodie", "Shirt", "Sweater", "Sweatshirt",
  "T-shirt", "Tank", "Top", "Coat", "Jacket", "Blazer", "Vest", "Jumpsuit",
];

const PAGE = 50;

// ─── layout helpers ──────────────────────────────────────────────────────────

function Card({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="card p-5">
      <div className="flex items-baseline justify-between mb-4 gap-3">
        <h3 className="font-semibold">{title}</h3>
        {hint && <span className="text-[11px] text-ink/40 text-right leading-tight max-w-48">{hint}</span>}
      </div>
      {children}
    </section>
  );
}

function Stat({
  label,
  value,
  sub,
  highlight,
}: {
  label: string;
  value: string | number | null;
  sub?: string;
  highlight?: boolean;
}) {
  return (
    <div className="card p-5">
      <div className="text-sm text-ink/60 mb-1">{label}</div>
      <div className={`text-3xl font-bold tabular-nums ${highlight ? "text-accent" : ""}`}>
        {value ?? "—"}
      </div>
      {sub && <div className="text-xs text-ink/70 mt-1">{sub}</div>}
    </div>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-xs text-ink/40 italic mt-2 leading-relaxed">{children}</p>
  );
}

function chip(active: boolean) {
  return `px-3 py-1.5 rounded-lg border text-sm ${
    active ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"
  }`;
}

function NoData({ msg = "Not enough data yet" }: { msg?: string }) {
  return <p className="text-sm text-ink/40 py-6 text-center">{msg}</p>;
}

// ─── chart components ────────────────────────────────────────────────────────

function TierChart({ rows }: { rows: Tier[] }) {
  if (!rows.length) return <NoData />;
  return (
    <div className="h-52">
      <ResponsiveContainer>
        <BarChart data={rows} margin={{ left: -20 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#00000012" />
          <XAxis dataKey="tier" tick={{ fontSize: 11 }} />
          <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
          <Tooltip formatter={(v: number) => [v, "Products"]} />
          <Bar dataKey="count" radius={[6, 6, 0, 0]}>
            {rows.map((r, i) => <Cell key={r.tier} fill={PALETTE[i % PALETTE.length]} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function CategoryBars({ rows }: { rows: CategoryRow[] }) {
  if (!rows.length) return <NoData />;
  const max = Math.max(...rows.map((r) => r.discounted_pct), 1);
  return (
    <ul className="space-y-3">
      {rows.slice(0, 8).map((r) => (
        <li key={r.category}>
          <div className="flex justify-between text-sm mb-1 gap-2">
            <span className="truncate flex-1">{r.category}</span>
            <span className="tabular-nums text-ink/60 shrink-0">
              {r.discounted}/{r.total} ({r.discounted_pct}%)
            </span>
          </div>
          <div className="h-2 rounded-full bg-ink/8 overflow-hidden">
            <div
              className="h-full rounded-full bg-accent"
              style={{ width: `${(r.discounted_pct / max) * 100}%` }}
            />
          </div>
          {r.price_drop_pct != null && (
            <div className="text-[11px] text-ink/40 mt-0.5">
              {r.price_drop_pct}% actual drops ({r.price_drops}/{r.comparable} comparable)
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function CurrencyPie({ rows }: { rows: CurrencyRow[] }) {
  if (!rows.length) return <NoData />;
  return (
    <div className="flex flex-col sm:flex-row sm:items-center gap-4">
      <div className="w-36 h-36 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie data={rows} dataKey="total" nameKey="currency" innerRadius={0} outerRadius={68} stroke="none">
              {rows.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
            </Pie>
            <Tooltip formatter={(v: number, _: string, props: { payload?: { currency: string } }) =>
              [`${v} products`, props.payload?.currency]} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="flex-1 space-y-2 min-w-0">
        {rows.map((r, i) => (
          <li key={r.currency + r.scope} className="text-sm">
            <div className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-sm shrink-0" style={{ background: PALETTE[i % PALETTE.length] }} />
              <span className="font-medium break-all">{r.currency} · {r.scope.replace("https://", "")}</span>
              <span className="ml-auto tabular-nums text-ink/60">{r.total}</span>
            </div>
            <div className="ml-5 text-[11px] text-ink/40">
              {r.discounted_pct}% of eligible products advertised
              {r.avg_discount_pct != null ? ` · avg ${r.avg_discount_pct}% off` : ""}
              {r.median != null ? ` · median ${formatPrice(r.median, r.currency)}` : ""}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function PriceDistribution({ rows }: { rows: CurrencyRow[] }) {
  const withQuantiles = rows.filter((r) => r.min != null && r.max != null);
  if (!withQuantiles.length) return <NoData />;
  return (
    <ul className="space-y-4">
      {withQuantiles.map((r) => (
        <li key={r.currency + r.scope}>
          <div className="flex justify-between text-sm mb-1">
            <span className="font-medium break-all">{r.currency} · {r.scope.replace("https://", "")}</span>
            <span className="text-ink/40">
              {formatPrice(r.min!, r.currency)} – {formatPrice(r.max!, r.currency)}
            </span>
          </div>
          <div className="relative h-4 bg-ink/8 rounded-full overflow-hidden">
            {r.q1 != null && r.q3 != null && r.max! > r.min! && (() => {
              const range = r.max! - r.min!;
              const left = ((r.q1 - r.min!) / range) * 100;
              const width = ((r.q3 - r.q1) / range) * 100;
              const med = ((r.median! - r.min!) / range) * 100;
              return (
                <>
                  <div
                    className="absolute top-0 bottom-0 bg-accent/30 rounded"
                    style={{ left: `${left}%`, width: `${width}%` }}
                  />
                  <div
                    className="absolute top-0 bottom-0 w-0.5 bg-accent"
                    style={{ left: `${med}%` }}
                  />
                </>
              );
            })()}
          </div>
          <div className="flex justify-between text-[11px] text-ink/40 mt-0.5">
            <span>Q1 {r.q1 != null ? formatPrice(r.q1, r.currency) : "—"}</span>
            <span>Median {r.median != null ? formatPrice(r.median, r.currency) : "—"}</span>
            <span>Q3 {r.q3 != null ? formatPrice(r.q3, r.currency) : "—"}</span>
          </div>
        </li>
      ))}
    </ul>
  );
}

function StoreTable({ rows }: { rows: StoreRow[] }) {
  if (!rows.length) return <NoData />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-ink/40 text-xs border-b border-ink/10">
            <th className="pb-2 font-medium">Store</th>
            <th className="pb-2 font-medium text-right">Eligible</th>
            <th className="pb-2 font-medium text-right">Missing comparison</th>
            <th className="pb-2 font-medium text-right">Advertised</th>
            <th className="pb-2 font-medium text-right">Avg off</th>
            <th className="pb-2 font-medium text-right">Actual drops</th>
            <th className="pb-2 font-medium text-right">Runs</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ink/5">
          {rows.map((r) => (
            <tr key={r.source_id} className="hover:bg-ink/2">
              <td className="py-2 max-w-48">
                <div className="truncate font-medium">{new URL(r.url).hostname}</div>
                {r.currency && <div className="text-xs text-ink/40">{r.currency}</div>}
              </td>
              <td className="py-2 text-right tabular-nums">{r.total}</td>
              <td className="py-2 text-right tabular-nums">{r.missing_compare}</td>
              <td className="py-2 text-right tabular-nums">
                {r.discounted} <span className="text-ink/40">({r.discounted_pct}%)</span>
              </td>
              <td className="py-2 text-right tabular-nums">
                {r.avg_discount_pct != null ? `${r.avg_discount_pct}%` : "—"}
              </td>
              <td className="py-2 text-right tabular-nums">
                {r.comparable > 0 ? (
                  <>
                    {r.price_drops}/{r.comparable}{" "}
                    <span className="text-ink/40">
                      ({r.price_drop_pct != null ? `${r.price_drop_pct}%` : "—"})
                    </span>
                  </>
                ) : (
                  <span className="text-ink/30">—</span>
                )}
              </td>
              <td className="py-2 text-right tabular-nums text-ink/60">{r.complete_runs}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── attribute breakdown components ──────────────────────────────────────────

function AttributeRows({
  rows,
  selected,
  onSelect,
  dimLabel,
}: {
  rows: AttributeRow[];
  selected: string | null;
  onSelect: (value: string | null) => void;
  dimLabel: string;
}) {
  if (!rows.length) return <NoData msg={`No ${dimLabel.toLowerCase()} data for these filters`} />;
  const max = Math.max(...rows.map((r) => r.advertised_pct), 1);
  return (
    <ul className="space-y-2">
      {rows.slice(0, 12).map((r) => (
        <li
          key={r.value}
          className={`cursor-pointer rounded-lg px-3 py-2 transition-colors ${
            selected === r.value
              ? "bg-accent/10 ring-1 ring-accent/40"
              : "hover:bg-ink/4"
          }`}
          role="button"
          aria-pressed={selected === r.value}
          tabIndex={0}
          onClick={() => onSelect(selected === r.value ? null : r.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              onSelect(selected === r.value ? null : r.value);
            }
          }}
        >
          <div className="flex justify-between text-sm mb-1 gap-2">
            <span className="font-medium truncate flex-1">
              {r.value}
              {r.small_sample && (
                <span className="ml-1.5 text-[10px] text-amber-600 font-normal">
                  n={r.count}
                </span>
              )}
            </span>
            <span className="tabular-nums text-ink/60 shrink-0">
              {r.advertised}/{r.count} ({r.advertised_pct}%)
            </span>
          </div>
          <div className="h-1.5 rounded-full bg-ink/8 overflow-hidden">
            <div
              className="h-full rounded-full bg-accent transition-all"
              style={{ width: `${(r.advertised_pct / max) * 100}%` }}
            />
          </div>
          <div className="flex flex-wrap justify-between text-[11px] text-ink/40 mt-0.5 gap-x-3">
            <span>
              {r.avg_discount_pct != null
                ? `Avg ${r.avg_discount_pct}% off (discounted only)`
                : "No advertised discounts"}
            </span>
            {r.median_eligible_price != null ? (
              <span>
                Median {formatPrice(r.median_eligible_price, r.currency ?? null)}{" "}
                {r.currency}
              </span>
            ) : r.currencies.length > 1 ? (
              <span>Mixed currencies — median not shown</span>
            ) : <span>Median needs a shared verified market</span>}
          </div>
          {r.missing_compare > 0 && (
            <div className="text-[11px] text-ink/30 mt-0.5">
              {r.missing_compare} without comparison price
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function AttributeCoverage({
  d,
  dimLabel,
}: {
  d: AttributeBreakdown;
  dimLabel: string;
}) {
  return (
    <p className="text-xs text-ink/50 leading-relaxed">
      {d.classified} of {d.total_eligible} eligible products classified by fashion_rules
      ({d.coverage_pct}%). Of those, {d.attribute_covered} carry a{" "}
      {dimLabel.toLowerCase()} attribute ({d.attribute_coverage_pct}%).
      {d.attribute_missing > 0 && (
        <> {d.attribute_missing} classified without {dimLabel.toLowerCase()}.</>
      )}
      {d.unclassified > 0 && (
        <> {d.unclassified} not recognised (accessories, non-garments, unsupported types).</>
      )}
      {" "}Median price is null when a group spans multiple currencies.
      {d.rows.some((r) => r.small_sample) && (
        <> Values with n&lt;5 are flagged but not excluded.</>
      )}
    </p>
  );
}

// ─── product list ────────────────────────────────────────────────────────────

function ProductRow({ p }: { p: ProductT }) {
  const hasAdv = (p.discount_pct ?? 0) > 0;
  const hasDrop = p.change_pct !== null && p.change_pct < 0;
  return (
    <li className="p-4 flex gap-4 items-start">
      <Swatch hue={(p.id * 47) % 360} src={p.image_url} className="h-16 w-12 shrink-0" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-col sm:flex-row sm:flex-wrap items-start justify-between gap-x-4 gap-y-1">
          <div className="min-w-0">
            <Link href={`/product/${p.id}`} className="font-semibold hover:underline break-words block">
              {p.name}
            </Link>
            <div className="text-sm text-ink/60">
              {[p.brand, p.category].filter(Boolean).join(" · ")}
              {!p.exclusion && <Link href={`/matches?product_id=${p.id}&from=markdowns`} className="ml-2 text-accentDark underline">Find similar styles</Link>}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm min-w-0">
            {p.price != null && (
              <span className="font-semibold tabular-nums">
                {p.price_max != null && p.price_max > p.price ? "From " : ""}{formatPrice(p.price, p.currency)} {p.currency}
              </span>
            )}
            {hasAdv && (
              <span className="chip bg-amber-50 border-amber-200 text-amber-700">
                <Advertised product={p} /> (advertised)
              </span>
            )}
            {hasDrop && (
              <span className="chip bg-blue-50 border-blue-200 text-blue-700">
                ↓ {Math.abs(p.change_pct!)}% average drop
                {p.change_since ? ` since ${formatDate(p.change_since)}` : ""}
              </span>
            )}
          </div>
        </div>
        {p.review_price && <div className="text-sm text-amber-800">Review unusual price</div>}
        {p.exclusion && <div className="text-sm">Excluded · {p.exclusion}</div>}
        {!p.exclusion && !hasAdv && (
          <div className="text-xs text-ink/60 mt-1"><Advertised product={p} /> {hasDrop ? "" : p.change_pct == null ? "· No comparable price history" : "· No observed drop"}</div>
        )}
      </div>
    </li>
  );
}

// ─── filter bar ──────────────────────────────────────────────────────────────

function Select({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (v: string) => void;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="border border-ink/15 rounded-lg px-3 py-1.5 text-sm bg-white max-w-48"
    >
      <option value="">{label}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  );
}

// ─── main page ───────────────────────────────────────────────────────────────

export default function MarkdownsPage() {
  const [days, setDays] = useState(30);
  const [category, setCategory] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [sort, setSort] = useState("discount");
  const [scope, setScope] = useState("eligible");
  const [onlyAdv, setOnlyAdv] = useState(false);
  const [onlyDrops, setOnlyDrops] = useState(false);
  const [offset, setOffset] = useState(0);

  // Attribute breakdown state
  const [attrDim, setAttrDim] = useState("Kind");
  const [attrValue, setAttrValue] = useState<string | null>(null);
  const [kindFilter, setKindFilter] = useState("");

  // Summary (aggregate + filter options)
  const summaryQ = new URLSearchParams({ days: String(days) });
  if (category) summaryQ.set("category", category);
  if (sourceId) summaryQ.set("source_id", sourceId);
  const totals = useFirstTotals<{
    as_of: string | null; eligible: number; discounted: number; covered: number; listings: number;
  }>("markdowns");
  const { data: summary, failed: summaryFailed, reload } = useApi<MarkdownSummary>(
    totals.ready ? `/markdowns?${summaryQ}` : null
  );
  // The initial counts apply to all stores and categories, never a filtered view.
  const [initial, setInitial] = useState(true);
  useEffect(() => { if (summary) setInitial(false); }, [summary]);
  const quick = initial && !sourceId && !category ? totals.data : undefined;
  const loadDetails = !!summary?.all_listings;

  // Persist filter options while summary reloads
  const [filterOpts, setFilterOpts] = useState<MarkdownSummary["filters"]>({
    categories: [],
    sources: [],
  });
  useEffect(() => {
    if (summary && !category) setFilterOpts(summary.filters);
  }, [summary, category]);

  // Attribute breakdown
  const attrQ = new URLSearchParams({ attribute: attrDim, days: String(days) });
  if (category) attrQ.set("category", category);
  if (sourceId) attrQ.set("source_id", sourceId);
  if (kindFilter && attrDim !== "Kind") attrQ.set("kind_filter", kindFilter);
  const { data: attrBreakdown, failed: attrFailed } = useApi<AttributeBreakdown>(
    loadDetails ? `/attribute-markdowns?${attrQ}` : null
  );

  // Product list — switches to attribute endpoint when a value is selected
  const prodQ = new URLSearchParams({
    days: String(days),
    sort,
    limit: String(PAGE),
    offset: String(offset),
  });
  if (category) prodQ.set("category", category);
  if (sourceId) prodQ.set("source_id", sourceId);
  if (scope !== "eligible") prodQ.set(scope, "true");
  if (onlyAdv) prodQ.set("only_advertised", "true");
  if (onlyDrops) prodQ.set("only_drops", "true");

  const attrProdQ = new URLSearchParams({
    attribute: attrDim,
    value: attrValue ?? "",
    days: String(days),
    sort,
    limit: String(PAGE),
    offset: String(offset),
  });
  if (category) attrProdQ.set("category", category);
  if (sourceId) attrProdQ.set("source_id", sourceId);
  if (kindFilter && attrDim !== "Kind") attrProdQ.set("kind_filter", kindFilter);

  const productsUrl = attrValue
    ? `/attribute-markdowns/products?${attrProdQ}`
    : `/markdowns/products?${prodQ}`;

  const { data: products, failed: productsFailed } = useApi<ProductList>(loadDetails ? productsUrl : null);

  const resetFilters = () => {
    setCategory("");
    setSourceId("");
    setScope("eligible");
    setOnlyAdv(false);
    setOnlyDrops(false);
    setOffset(0);
    setAttrValue(null);
  };
  const hasFilters = !!(scope !== "eligible" || category || sourceId || onlyAdv || onlyDrops || attrValue);

  const setDaysAndReset = (d: number) => {
    setDays(d);
    setOffset(0);
    setAttrValue(null);
  };

  const handleAttrValueSelect = (value: string | null) => {
    setAttrValue(value);
    setOffset(0);
  };

  const handleAttrDimChange = (dim: string) => {
    setAttrDim(dim);
    setAttrValue(null);
    setOffset(0);
  };

  const attrDimLabel = ATTRIBUTE_DIMS.find((a) => a.key === attrDim)?.label ?? attrDim;

  const d = summary;

  return (
    <div className="space-y-6">
      {/* Header */}
      <header>
        <h1 className="font-display text-4xl font-bold">Markdown Intelligence</h1>
        <p className="mt-2 text-sm text-ink/60 max-w-2xl">
          Advertised discounts and observed price drops across
          your watched stores. Promo conditions are not in the feed and are therefore unknown.
        </p>
        {d?.tracking.as_of && (
          <p className="mt-1 text-xs text-ink/40">
            Latest collection {formatDate(d.tracking.as_of)}
            {d.tracking.since ? ` · earliest baseline ${formatDate(d.tracking.since)}` : ""}
            {" · "}{d.tracking.complete_sources} of {d.tracking.sources} stores with complete data · {d.tracking.stale_sources} stale
          </p>
        )}
      </header>

      {/* Lookback range */}
      <div className="flex flex-wrap gap-1">
        {RANGES.map((r) => (
          <button
            key={r.days}
            aria-pressed={days === r.days}
            onClick={() => setDaysAndReset(r.days)}
            className={chip(days === r.days)}
          >
            {r.label}
          </button>
        ))}
      </div>

      {summaryFailed && <p role="alert" className="text-sm">Unable to load the full report. <button className="underline" onClick={reload}>Retry</button></p>}
      {!d && <>
        {!summaryFailed && <p role="status" className="text-sm text-ink/70">
          {quick?.as_of ? `Latest collection ${formatDate(quick.as_of)} · Loading price history and charts…`
            : totals.failed && initial ? "Quick totals unavailable. Loading the full report…" : "Loading markdowns…"}
        </p>}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {quick && <>
            <Stat label="Eligible products" value={quick.eligible} sub={`Of ${quick.listings} listings`} />
            <Stat label="Advertised discounts" highlight
              value={quick.covered ? `${(100 * quick.discounted / quick.eligible).toFixed(1)}%` : "—"}
              sub={quick.covered ? `${quick.discounted} of ${quick.eligible} eligible` : "No comparison prices"} />
          </>}
          {!summaryFailed && ["Eligible products", "Advertised discounts", "Actual price drops", "Discounted when first observed"].slice(quick ? 2 : 0).map(label =>
            <div key={label} className="card p-4" aria-hidden="true">
              <p className="text-sm text-ink/70">{label}</p>
              <div className="mt-3 h-7 w-2/3 rounded bg-ink/10 motion-safe:animate-pulse" />
            </div>)}
        </div>
      </>}

      {d && d.tracking.sources === 0 && (
        <div className="card p-8 text-sm">
          <p>Your watchlist has no sources yet. Add stores in{" "}
            <Link href="/watchlists" className="text-accentDark underline">Watchlists</Link>{" "}
            to see markdown analytics.
          </p>
        </div>
      )}

      {d && d.all_listings === 0 && d.tracking.sources > 0 && (
        <div className="card p-8 text-sm">
          {category || sourceId ? (
            <p>No products match these filters. <button className="underline" onClick={resetFilters}>Clear filters</button></p>
          ) : <p>No products from complete collection runs yet. Check back after the next successful collection.</p>}
        </div>
      )}

      {d && d.all_listings > 0 && (
        <div className="text-sm text-ink/70">
          {d.total} eligible of {d.all_listings} listings · {d.missing_compare} eligible products lack a comparison price.
          {" "}{d.all_listings - d.total} excluded for unavailable stock, invalid prices, unknown currency or data older than 26 hours.
          {" "}Use All listings below to inspect exclusions.
          <p className="mt-1">The raw feed shows a higher comparison price on {d.raw_advertised} listings.
            {" "}{d.raw_advertised - d.advertised.count} have no eligible discount.</p>
        </div>
      )}

      {d && d.all_listings > 0 && (
        <>
          {/* KPI strip */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <Stat
              label="Eligible products"
              value={d.total}
              sub="Latest complete run per store"
            />
            <Stat
              label="Advertised discounts"
              value={d.total > d.missing_compare ? `${d.advertised.penetration_pct}%` : "—"}
              sub={d.total === d.missing_compare ? "No comparison prices" : `${d.advertised.count} of ${d.total} eligible${d.advertised.avg_discount_pct != null ? ` · avg ${d.advertised.avg_discount_pct}% off` : ""}`}
              highlight
            />
            <Stat
              label="Actual price drops"
              value={d.price_drops.comparable > 0 ? `${d.price_drops.penetration_pct}%` : "—"}
              sub={
                d.price_drops.comparable > 0
                  ? `${d.price_drops.count} of ${d.price_drops.comparable} comparable${d.price_drops.avg_drop_pct != null ? ` · avg ${d.price_drops.avg_drop_pct}%` : ""}`
                  : "Needs eligible variants on two dates"
              }
            />
            <Stat
              label="Discounted when first observed"
              value={d.day_one_sale.new_products > 0 ? `${d.day_one_sale.penetration_pct}%` : "—"}
              sub={
                d.day_one_sale.new_products > 0
                  ? `${d.day_one_sale.with_discount} of ${d.day_one_sale.new_products} eligible first observations`
                  : "No eligible first observations"
              }
            />
          </div>

          {/* Disclaimer notes */}
          <div className="card p-4 space-y-1 text-xs text-ink/50">
            <p><span className="font-medium text-amber-600">Advertised:</span> {d.advertised.note}</p>
            <p><span className="font-medium text-blue-600">Price drops:</span> {d.price_drops.note}</p>
            <p>{d.day_one_sale.note}</p>
          </div>

          {/* Charts row 1 */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card title="Advertised Discount Depth" hint="Eligible products by discount tier">
              <TierChart rows={d.advertised.by_tier} />
            </Card>
            <Card title="Prices by currency and market or store" hint="Median line · IQR shaded">
              <PriceDistribution rows={d.by_currency} />
            </Card>
          </div>

          {/* Charts row 2 */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card title="By Category" hint="Share of eligible products with advertised discounts">
              <CategoryBars rows={d.by_category} />
            </Card>
            <Card title="Eligible products by currency and market or store">
              <CurrencyPie rows={d.by_currency} />
            </Card>
          </div>

          {/* Store breakdown */}
          <Card title="By Store" hint="Advertised share uses eligible products. Observed drops use products comparable across two dates.">
            <StoreTable rows={d.by_store} />
          </Card>

          {/* ── Attribute Breakdown ── */}
          <section className="space-y-4">
            <div>
              <h2 className="font-display text-2xl font-bold">By Attribute</h2>
              <p className="mt-1 text-sm text-ink/60 max-w-2xl">
                Advertised discount share and median eligible price by fashion attribute.
                Classified using deterministic keyword rules — no AI tokens.
                Click a row to filter the product drilldown below.
              </p>
            </div>

            {/* Attribute dimension selector */}
            <div className="flex flex-wrap gap-1">
              {ATTRIBUTE_DIMS.map((a) => (
                <button
                  key={a.key}
                  aria-pressed={attrDim === a.key}
                  onClick={() => handleAttrDimChange(a.key)}
                  className={chip(attrDim === a.key)}
                >
                  {a.label}
                </button>
              ))}
            </div>

            {/* Kind filter (not shown when attribute is already Kind) */}
            {attrDim !== "Kind" && (
              <div className="flex items-center gap-3">
                <Select
                  label="All garment types"
                  value={kindFilter}
                  options={GARMENT_KINDS.map((k) => ({ value: k, label: k }))}
                  onChange={(v) => { setKindFilter(v); setAttrValue(null); }}
                />
                <span className="text-xs text-ink/40">
                  Filter to one garment type for more comparable results
                </span>
              </div>
            )}

            {attrFailed && (
              <p role="alert" className="text-sm">Unable to load attribute data.</p>
            )}
            {!attrBreakdown && !attrFailed && (
              <div className="card p-5 animate-pulse h-32" />
            )}

            {attrBreakdown && attrBreakdown.total_eligible === 0 && (
              <div className="card p-6 text-sm text-ink/60">
                No eligible products to classify.
              </div>
            )}

            {attrBreakdown && attrBreakdown.total_eligible > 0 && (
              <>
                <AttributeCoverage d={attrBreakdown} dimLabel={attrDimLabel} />

                {attrBreakdown.rows.length === 0 ? (
                  <div className="card p-6 text-sm text-ink/60">
                    No products carry a {attrDimLabel.toLowerCase()} attribute in this selection.
                    {kindFilter && attrDim !== "Kind" && (
                      <> Try removing the garment type filter.</>
                    )}
                  </div>
                ) : (
                  <Card
                    title={`Advertised discount by ${attrDimLabel.toLowerCase()}`}
                    hint="Click a row to filter the product drilldown"
                  >
                    <AttributeRows
                      rows={attrBreakdown.rows}
                      selected={attrValue}
                      onSelect={handleAttrValueSelect}
                      dimLabel={attrDimLabel}
                    />
                  </Card>
                )}
              </>
            )}
          </section>

          {/* Product drill-down */}
          <section className="space-y-3">
            <h2 className="font-display text-2xl font-bold">Product Drill-Down</h2>

            {/* Attribute filter indicator */}
            {attrValue && (
              <div className="flex items-center gap-2 text-sm">
                <span className="chip bg-accent/10 border-accent/20 text-accent font-medium">
                  {attrDimLabel}: {attrValue}
                </span>
                <button
                  onClick={() => handleAttrValueSelect(null)}
                  className="text-ink/50 hover:text-ink text-xs underline"
                  aria-label="Clear attribute filter"
                >
                  Clear
                </button>
              </div>
            )}

            {/* Filter bar */}
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex flex-wrap gap-1">
                {SORTS.map((s) => (
                  <button
                    key={s.key}
                    aria-pressed={sort === s.key}
                    onClick={() => { setSort(s.key); setOffset(0); }}
                    className={chip(sort === s.key)}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap gap-2 ml-auto items-center">
                <Select
                  label="All categories"
                  value={category}
                  options={filterOpts.categories.map((c) => ({ value: c, label: c }))}
                  onChange={(v) => { setCategory(v); setOffset(0); }}
                />
                <Select
                  label="All stores"
                  value={sourceId}
                  options={filterOpts.sources.map((s) => ({
                    value: String(s.id),
                    label: `${new URL(s.url).hostname}${s.currency ? ` (${s.currency})` : ""}`,
                  }))}
                  onChange={(v) => { setSourceId(v); setOffset(0); }}
                />
                {!attrValue && (
                  <>
                    <select className="border border-ink/15 rounded-lg px-3 py-1.5 text-sm bg-white" aria-label="Listing scope" value={scope}
                      onChange={e => { setScope(e.target.value); setOnlyAdv(false); setOnlyDrops(false); setOffset(0); }}>
                      <option value="eligible">Eligible products</option>
                      <option value="missing_compare">Missing comparison price</option>
                      <option value="all_listings">All listings</option>
                    </select>
                    <label className="flex items-center gap-1.5 text-sm cursor-pointer">
                      <input
                        type="checkbox"
                        disabled={scope === "missing_compare"}
                        checked={onlyAdv}
                        onChange={(e) => { setOnlyAdv(e.target.checked); setOffset(0); }}
                        className="accent-ink"
                      />
                      Advertised only
                    </label>
                    <label className="flex items-center gap-1.5 text-sm cursor-pointer">
                      <input
                        type="checkbox"
                        checked={onlyDrops}
                        onChange={(e) => { setOnlyDrops(e.target.checked); setOffset(0); }}
                        className="accent-ink"
                      />
                      Drops only
                    </label>
                  </>
                )}
                {hasFilters && (
                  <button onClick={resetFilters} className="text-sm text-accentDark hover:underline">
                    Clear filters
                  </button>
                )}
              </div>
            </div>

            {products && (
              <p className="text-sm text-ink/60">
                {products.total} matching listings
                {attrValue && (
                  <span className="text-ink/40">
                    {" "}with {attrDimLabel.toLowerCase()} = {attrValue}
                  </span>
                )}
              </p>
            )}
            {productsFailed && <p role="alert" className="text-sm">Unable to load products.</p>}
            {!products && !productsFailed && (
              <div className="card p-5 animate-pulse h-24" />
            )}

            {products && products.total === 0 && (
              <div className="card p-8 text-sm">
                {hasFilters ? (
                  <p>
                    No products match these filters.{" "}
                    <button onClick={resetFilters} className="text-accentDark font-medium hover:underline">
                      Clear filters
                    </button>
                  </p>
                ) : (
                  <p>No products yet.</p>
                )}
              </div>
            )}

            {products && products.total > 0 && (
              <>
                <ul className="card divide-y divide-ink/10">
                  {products.items.map((p) => <ProductRow key={p.id} p={p} />)}
                </ul>
                {products.total > PAGE && (
                  <div className="flex items-center gap-3 text-sm">
                    <button
                      disabled={offset === 0}
                      onClick={() => setOffset(Math.max(0, offset - PAGE))}
                      className="btn !py-1.5 disabled:opacity-40 disabled:pointer-events-none"
                    >
                      Previous
                    </button>
                    <span>
                      {offset + 1}–{offset + products.items.length} of {products.total}
                    </span>
                    <button
                      disabled={offset + PAGE >= products.total}
                      onClick={() => setOffset(offset + PAGE)}
                      className="btn !py-1.5 disabled:opacity-40 disabled:pointer-events-none"
                    >
                      Next
                    </button>
                  </div>
                )}
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}
