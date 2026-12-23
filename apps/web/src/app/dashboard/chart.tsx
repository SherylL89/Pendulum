"use client";

import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export type CategoryTrend = {
  category: string; count: number; change: number | null; new: number | null;
  delisted: number | null; markdown_pct: number | null;
};

const signed = (n: number) => (n > 0 ? `+${n}` : String(n));

/** Net change in listed products, or the current counts until there are two collections to compare. */
export default function CategoryChart({ data }: { data: CategoryTrend[] }) {
  const compared = data.some((d) => d.change !== null);
  const rows = data.slice(0, 8);
  return (
    <>
      <p className="text-sm text-ink/60 mb-4">
        {compared ? "Net change in listed products" : "Listed products. Changes appear after a second complete collection."}
      </p>
      <div className="h-72">
        <ResponsiveContainer>
          <BarChart data={rows} margin={{ left: -20 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#00000012" />
            <XAxis dataKey="category" tick={{ fontSize: 12 }} />
            <YAxis tick={{ fontSize: 12 }} allowDecimals={false} />
            <ReferenceLine y={0} stroke="#00000040" />
            <Tooltip formatter={(v: number) => (compared ? [signed(v), "Net change"] : [v, "Products"])} />
            <Bar dataKey={compared ? "change" : "count"} radius={[6, 6, 0, 0]}>
              {rows.map((r) => <Cell key={r.category} fill={(r.change ?? 0) >= 0 ? "#4633E8" : "#141414"} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}
