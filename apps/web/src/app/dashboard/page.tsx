"use client";

import Link from "next/link";
import { useState } from "react";
import { useCurrentUser } from "@/lib/auth";
import { useApi } from "@/lib/useApi";
import ScopeBar from "@/components/ScopeBar";
import ProductCard from "@/components/ProductCard";
import SnapshotButton from "@/components/SnapshotButton";
import CategoryChart, { type CategoryTrend } from "./chart";
import DashboardAnalytics from "./analytics";
import type { ProductT, Tracking } from "@/lib/api";
import { formatDate } from "@/lib/signals";

type Dash = {
  preference: { categories: string[]; competitors: string[] };
  tracking: Tracking & { observed_on: string | null; since: string | null };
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

const chip = (active: boolean) =>
  `px-3 py-1.5 rounded-lg border text-sm ${active ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"}`;

export default function Dashboard() {
  const user = useCurrentUser();
  const [days, setDays] = useState(7);
  const [category, setCategory] = useState("");
  const { data: d, failed } = useApi<Dash>(`/dashboard?days=${days}`);
  // Only categories with products can filter the analytics.
  const choices = d ? d.preference.categories.filter((c) => d.categories.some((x) => x.category === c && x.count)) : [];

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-4xl font-bold">Overview Dashboard</h1>
          <p className="text-ink/60 mt-1 text-sm">
            {d?.tracking.observed_on
              ? `Collected ${formatDate(d.tracking.observed_on)}` +
                (d.tracking.since ? `, compared with ${formatDate(d.tracking.since)}` : "")
              : "Products and prices at the stores you track"}
          </p>
        </div>
        <div className="flex items-center gap-4">
          <div className="flex gap-1">
            {RANGES.map((r) => (
              <button key={r.days} aria-pressed={days === r.days} onClick={() => setDays(r.days)} className={chip(days === r.days)}>
                {r.label}
              </button>
            ))}
          </div>
          {user.role === "admin" && <SnapshotButton />}
        </div>
      </header>

      {failed && <p role="alert">Unable to load data.</p>}
      {!d && !failed && <p>Loading…</p>}
      {d && (
        <>
          <ScopeBar categories={d.preference.categories} competitors={d.preference.competitors} />
          {d.stats.all_items === 0 ? (
            <div className="card p-8 text-sm">
              {d.tracking.sources === 0 ? (
                <p>
                  You are not tracking any stores yet.{" "}
                  <Link href="/onboarding" className="text-accentDark font-medium hover:underline">Add competitor stores</Link>
                </p>
              ) : (
                <p>No complete collection of your stores yet. Check back after the next one.</p>
              )}
            </div>
          ) : (
            <>
              <div className="grid grid-cols-3 gap-4">
                <Stat label="Products listed" value={d.stats.all_items} />
                <Stat label="New products" value={d.stats.new_items} />
                <Stat label="Products on sale" value={d.stats.sale_items} />
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="card p-5">
                  <h2 className="font-semibold">Assortment by category</h2>
                  <CategoryChart data={d.categories} />
                </div>
                <div className="card p-5">
                  <h2 className="font-semibold mb-4">Largest price changes</h2>
                  {d.movers.length === 0 && (
                    <p className="text-sm text-ink/60">
                      {d.tracking.since ? "No price changes in this period." : "Price changes appear after a second complete collection."}
                    </p>
                  )}
                  <div className="grid grid-cols-2 gap-3">
                    {d.movers.slice(0, 4).map((p) => <ProductCard key={p.id} product={p} />)}
                  </div>
                </div>
              </div>
            </>
          )}
        </>
      )}

      {/* Independent of the period, so changing it does not reload these. */}
      {choices.length > 0 && (
        <div className="flex gap-1">
          {["", ...choices].map((c) => (
            <button key={c} aria-pressed={category === c} onClick={() => setCategory(c)} className={chip(category === c)}>
              {c || "All categories"}
            </button>
          ))}
        </div>
      )}
      {(!d || d.stats.all_items > 0) && <DashboardAnalytics category={category} />}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="card p-5">
      <div className="text-sm text-ink/60">{label}</div>
      {value === null
        ? <div className="mt-2 text-sm text-ink/60">Needs a second collection</div>
        : <div className="font-display text-3xl font-extrabold mt-1">{value.toLocaleString()}</div>}
    </div>
  );
}
