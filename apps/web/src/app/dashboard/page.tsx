"use client";

import Link from "next/link";
import RefreshStores from "@/components/RefreshStores";
import Preview from "./Preview";
import { useEffect, useState } from "react";
import { useCurrentUser } from "@/lib/auth";
import { useApi } from "@/lib/useApi";
import ScopeBar from "@/components/ScopeBar";
import SnapshotButton from "@/components/SnapshotButton";
import Swatch from "@/components/Swatch";
import CategoryChart, { type CategoryTrend } from "./chart";
import DashboardAnalytics from "./analytics";
import type { ProductT, Tracking } from "@/lib/api";
import { formatDate } from "@/lib/signals";

type Dash = {
  preference: { categories: string[]; competitors: string[] };
  tracking: Tracking & { complete_sources: number; stale_sources: number; observed_on: string | null; since: string | null };
  pricing: { eligible: number; missing_compare: number; comparable: number };
  stats: { all_items: number; new_items: number | null; sale_items: number };
  movers: ProductT[];
  categories: CategoryTrend[];
};

const RANGES = [
  { label: "1 week", days: 7 },
  { label: "1 month", days: 30 },
  { label: "3 months", days: 90 },
  { label: "6 months", days: 182 },
  { label: "1 year", days: 365 },
];

const rangeBtn = (active: boolean) =>
  `px-4 py-1.5 rounded-full border text-sm transition-colors ${
    active
      ? "bg-ink text-white border-ink font-medium"
      : "border-ink/20 text-ink/70 hover:border-ink/40 hover:text-ink"
  }`;

const categoryBtn = (active: boolean) =>
  `px-3 py-1.5 rounded-lg border text-sm transition-colors ${
    active ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"
  }`;

export default function Dashboard() {
  const user = useCurrentUser();
  const [days, setDays] = useState(7);
  const [category, setCategory] = useState("");
  const { data: d, failed, reload } = useApi<Dash>(`/dashboard?days=${days}`);
  // Keep polling and completion feedback mounted when useApi clears data on reload.
  const [hasStores, setHasStores] = useState(false);
  useEffect(() => {
    if (d) setHasStores(d.tracking.sources > 0);
  }, [d]);
  // Only categories with products can filter the analytics.
  const choices = d
    ? d.preference.categories.filter((c) =>
        d.categories.some((x) => x.category === c && x.count)
      )
    : [];

  return (
    <div className="space-y-6">
      {/* Header: title + freshness left, refresh + operator controls right */}
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-4xl font-bold">Dashboard</h1>
          <p className="text-ink/60 mt-1 text-sm">
            {d?.tracking.observed_on
              ? `Collected ${formatDate(d.tracking.observed_on)}` +
                (d.tracking.since ? `, compared with ${formatDate(d.tracking.since)}` : "")
              : "Products and prices at the stores you track"}
          </p>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {user.operator && <SnapshotButton />}
          {hasStores && <RefreshStores onFinish={reload} compact />}
        </div>
      </header>

      {/* Time range pills */}
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Time range">
        {RANGES.map((r) => (
          <button
            key={r.days}
            aria-pressed={days === r.days}
            onClick={() => setDays(r.days)}
            className={rangeBtn(days === r.days)}
          >
            {r.label}
          </button>
        ))}
      </div>

      {failed && <p role="alert" className="text-sm text-red-700">Unable to load data.</p>}
      {!d && !failed && <p className="text-sm text-ink/60">Loading…</p>}

      {d && (
        <>
          {d.stats.all_items === 0 ? (
            <Preview stores={d.tracking.sources} viewer={user.role === "viewer"} />
          ) : (
            <>
              {/* Today's insights — derived strictly from live API state */}
              <TodaysInsights data={d} />

              {/* Stat strip — responsive 1 → 3 col, unified panel with internal dividers */}
              <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-ink/10 border border-ink/10 rounded-xl bg-white overflow-hidden">
                <Stat label="Products listed" value={d.stats.all_items} />
                <Stat label="Newly observed" value={d.stats.new_items} />
                <Stat
                  label="Advertised discounts"
                  value={d.stats.sale_items}
                  noData={
                    d.pricing.missing_compare >= d.pricing.eligible
                  }
                />
              </div>

              {/* Coverage note */}
              <p className="text-sm text-ink/60">
                {d.pricing.eligible} eligible products · {d.pricing.missing_compare} without a comparison price · {d.stats.all_items - d.pricing.eligible} excluded.
                {" "}Prices require stock, a positive amount and a known currency.
                {" "}{d.tracking.complete_sources} of {d.tracking.sources} stores have complete data.
                {d.tracking.stale_sources > 0 && ` ${d.tracking.stale_sources} excluded from pricing after 26 hours.`}
                {!d.tracking.since && " First collection establishes a baseline."}
              </p>

              {/* Scope filter */}
              <ScopeBar
                categories={d.preference.categories}
                competitors={d.preference.competitors}
              />

              {/* Charts */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="card p-5">
                  <h2 className="font-semibold">Assortment by category</h2>
                  <CategoryChart data={d.categories} />
                </div>
                <div className="card p-5">
                  <h2 className="font-semibold mb-3">Largest price changes</h2>
                  {d.movers.length === 0 ? (
                    <p className="text-sm text-ink/60">
                      {d.pricing.comparable
                        ? "No changes among comparable products."
                        : "No eligible variants observed on two complete dates."}
                    </p>
                  ) : (
                    <div className="divide-y divide-ink/10 -mt-1">
                      {d.movers.map((p) => (
                        <MoverRow key={p.id} product={p} />
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </>
      )}

      {/* Category filter + analytics — independent of the period */}
      {choices.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {["", ...choices].map((c) => (
            <button
              key={c}
              aria-pressed={category === c}
              onClick={() => setCategory(c)}
              className={categoryBtn(category === c)}
            >
              {c || "All categories"}
            </button>
          ))}
        </div>
      )}
      {d && d.stats.all_items > 0 && <DashboardAnalytics category={category} />}
    </div>
  );
}

/* ——— Stat strip cell ——— */

function Stat({
  label,
  value,
  noData = false,
}: {
  label: string;
  value: number | null;
  noData?: boolean;
}) {
  return (
    <div className="p-5 sm:p-6">
      <div className="text-xs uppercase tracking-wide font-semibold text-ink/70 mb-2">{label}</div>
      {noData ? (
        <p className="text-sm text-ink/70">No comparison prices</p>
      ) : value === null ? (
        <p className="text-sm text-ink/70">Needs a second collection</p>
      ) : (
        <div className="font-display text-3xl font-extrabold tabular-nums">{value.toLocaleString()}</div>
      )}
    </div>
  );
}

/* ——— Today's insights ——— */

type InsightKind = "store" | "trend-down" | "trend-up" | "new" | "info";

type Insight = {
  kind: InsightKind;
  text: string;
  detail: string;
  href?: string;
  linkLabel?: string;
};

function buildInsights(d: Dash): Insight[] {
  const rows: Insight[] = [];

  // Store health: stale data excluded from pricing
  if (d.tracking.stale_sources > 0) {
    const n = d.tracking.stale_sources;
    rows.push({
      kind: "store",
      text: `${n} ${n === 1 ? "store" : "stores"} overdue for data`,
      detail: "Data older than 26 hours is excluded from pricing.",
      href: "/watchlists",
      linkLabel: "Review watchlists",
    });
  } else if (d.tracking.complete_sources < d.tracking.sources && d.tracking.sources > 0) {
    const pending = d.tracking.sources - d.tracking.complete_sources;
    rows.push({
      kind: "store",
      text: `${pending} ${pending === 1 ? "store" : "stores"} without complete data`,
      detail: "Check the latest collection attempt in Watchlists.",
      href: "/watchlists",
      linkLabel: "Review watchlists",
    });
  }

  // Top price mover — largest change in the selected period
  const top = d.movers[0];
  if (top && top.change_pct && top.change_since) {
    const absPct = Math.abs(top.change_pct);
    const isDown = top.change_pct < 0;
    rows.push({
      kind: isDown ? "trend-down" : "trend-up",
      text: `${top.name} ${isDown ? "fell" : "rose"} ${absPct}%`,
      detail: `Since ${formatDate(top.change_since)}.${top.review_price ? " Check this unusual price." : ""}`,
      href: `/product/${top.id}`,
      linkLabel: "View product",
    });
  }

  if (!d.tracking.since) {
    rows.push({
      kind: "info",
      text: "First collection establishes a baseline",
      detail: "Collect again on a later date to identify new listings and price changes.",
    });
  }

  return rows;
}

function TodaysInsights({ data }: { data: Dash }) {
  const rows = buildInsights(data);
  if (!rows.length) return null;
  return (
    <section aria-label="Today's insights">
      <h2 className="font-display text-lg font-bold mb-3">Today&apos;s insights</h2>
      <div className="card divide-y divide-ink/10">
        {rows.map((row, i) => <InsightItem key={i} row={row} />)}
      </div>
    </section>
  );
}

function InsightItem({ row }: { row: Insight }) {
  return (
    <div className="grid grid-cols-[auto_minmax(0,1fr)] sm:grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-x-3 gap-y-2 px-4 py-4 [overflow-wrap:anywhere]">
      <span className="shrink-0 mt-0.5 h-8 w-8 rounded-lg bg-accent/10 grid place-items-center text-accent" aria-hidden="true">
        <KindIcon kind={row.kind} />
      </span>
      <div className="flex-1 min-w-0">
        <p className="font-semibold text-sm leading-snug">{row.text}</p>
        <p className="text-sm text-ink/60 mt-0.5">{row.detail}</p>
      </div>
      {row.href && row.linkLabel && (
        <Link
          href={row.href}
          className="col-start-2 sm:col-start-3 self-center text-sm font-medium text-accent hover:underline whitespace-nowrap"
        >
          {row.linkLabel} →
        </Link>
      )}
    </div>
  );
}

function KindIcon({ kind }: { kind: InsightKind }) {
  if (kind === "store") return (
    <svg width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24" aria-hidden>
      <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
      <polyline points="9 22 9 12 15 12 15 22" />
    </svg>
  );
  if (kind === "trend-down") return (
    <svg width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24" aria-hidden>
      <polyline points="23 18 13.5 8.5 8.5 13.5 1 6" />
      <polyline points="17 18 23 18 23 12" />
    </svg>
  );
  if (kind === "trend-up") return (
    <svg width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24" aria-hidden>
      <polyline points="23 6 13.5 15.5 8.5 10.5 1 18" />
      <polyline points="17 6 23 6 23 12" />
    </svg>
  );
  if (kind === "new") return (
    <svg width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24" aria-hidden>
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="8" x2="12" y2="16" />
      <line x1="8" y1="12" x2="16" y2="12" />
    </svg>
  );
  // info
  return (
    <svg width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" viewBox="0 0 24 24" aria-hidden>
      <circle cx="12" cy="12" r="10" />
      <line x1="12" y1="16" x2="12" y2="12" />
      <line x1="12" y1="8" x2="12.01" y2="8" />
    </svg>
  );
}

/* ——— Compact price mover row (replaces ProductCard for the top-movers list) ——— */

function MoverRow({ product: p }: { product: ProductT }) {
  const pct = p.change_pct;
  const isDown = (pct ?? 0) < 0;
  return (
    <Link
      href={`/product/${p.id}`}
      className="flex items-center gap-3 py-3 hover:bg-paper transition-colors -mx-5 px-5 group"
    >
      <Swatch hue={(p.id * 47) % 360} src={p.image_url} className="h-12 w-10 shrink-0 rounded-lg" />
      <div className="flex-1 min-w-0">
        <p className="font-medium text-sm leading-snug truncate group-hover:underline">{p.name}</p>
        <p className="text-xs text-ink/70">{p.category}</p>
      </div>
      <div className="shrink-0 text-right">
        {pct !== null && (
          <span className={`block text-sm font-semibold tabular-nums ${isDown ? "delta-down" : "delta-up"}`}>
            {pct === 0 ? "<0.01" : (isDown ? "" : "+") + pct}%
          </span>
        )}
        {p.change_since && (
          <span className="block text-xs text-ink/70">Since {formatDate(p.change_since)}</span>
        )}
        {p.review_price && <span className="block text-xs text-amber-800">Check price</span>}
      </div>
    </Link>
  );
}
