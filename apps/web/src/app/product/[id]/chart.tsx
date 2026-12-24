"use client";

import { useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatDate, formatPrice } from "@/lib/signals";

const RANGES = [
  { label: "1W", days: 7 },
  { label: "1M", days: 30 },
  { label: "3M", days: 90 },
  { label: "ALL", days: Infinity },
];

export type Day = {
  date: string; price_min: number | null; price_max: number | null; discount_pct: number | null; variants: number; available: number;
};

/** Counted back from the last observation, so a product that left the feed still shows its history. */
export default function PriceChart({ history: full, currency }: { history: Day[]; currency: string | null }) {
  const [days, setDays] = useState(30);
  if (!full.length) return <p className="text-sm text-ink/60">No complete collection has seen this product yet.</p>;

  const last = Date.parse(full[full.length - 1].date);
  const history = full.filter((h) => last - Date.parse(h.date) < days * 86400000);
  const range = history.some((h) => h.price_max != null && h.price_min != null && h.price_max > h.price_min);
  return (
    <div>
      <div className="flex gap-1 mb-3">
        {RANGES.map((r) => (
          <button
            key={r.label}
            aria-pressed={days === r.days}
            onClick={() => setDays(r.days)}
            className={`px-3 py-1 rounded-lg border text-xs font-medium ${
              days === r.days ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"
            }`}
          >
            {r.label}
          </button>
        ))}
      </div>
      <div className="h-72">
        <ResponsiveContainer>
          <LineChart data={history} margin={{ left: 10 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#00000012" />
            <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={40} tickFormatter={formatDate} />
            <YAxis tick={{ fontSize: 11 }} domain={["auto", "auto"]} tickFormatter={(v: number) => formatPrice(v, currency)} width={70} />
            <Tooltip
              formatter={(v: number) => formatPrice(v, currency)}
              labelFormatter={(date: string) => {
                const day = history.find((h) => h.date === date);
                return formatDate(date) + (day ? `, ${day.available} of ${day.variants} variants in stock` : "");
              }}
            />
            <Line type="stepAfter" dataKey="price_min" name={range ? "Lowest price" : "Price"} stroke="#4633E8" strokeWidth={2} dot={history.length < 15} />
            {range && <Line type="stepAfter" dataKey="price_max" name="Highest price" stroke="#141414" strokeWidth={2} dot={history.length < 15} />}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
