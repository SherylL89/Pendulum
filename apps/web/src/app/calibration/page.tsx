"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";
import { useApi } from "@/lib/useApi";

type Results = {
  sample_size: number;
  correlation: number | null;
  confidence_interval: [number, number] | null;
  points: { velocity: number; units: number }[];
  groups: { confidence: string; mean_units: number; samples: number }[];
};

export default function Calibration() {
  const router = useRouter();
  const store = useApi<{ connected: boolean; shop_domain: string }>("/store/status");
  const { data, failed, reload } = useApi<Results>(store.data?.connected ? "/calibration/results" : null);
  useEffect(() => {
    if (store.data && !store.data.connected) router.replace("/settings/store");
  }, [store.data, router]);

  if (store.failed || failed) return <button className="btn m-8" onClick={store.failed ? store.reload : reload}>Retry loading calibration</button>;
  if (!store.data?.connected || !data) return <p className="p-8">Loading…</p>;
  const r = data.correlation;
  return <div className="max-w-4xl space-y-6">
    <header>
      <p className="text-sm text-ink/60">{store.data.shop_domain}</p>
      <h1 className="text-3xl font-bold">How accurate are we?</h1>
    </header>
    <section className="card p-6 space-y-3">
      <h2 className="font-semibold">Sellout velocity vs. units ordered</h2>
      {r !== null ? <>
        <p className="text-4xl font-semibold tabular-nums">{r.toFixed(2)}</p>
        <p>Pearson correlation across {data.sample_size} product windows. Values near +1 mean faster sellouts tend to coincide with more units ordered. Values near 0 suggest little linear relationship.</p>
        <p className="text-sm text-ink/70">{data.confidence_interval
          ? "Approximate 95% confidence interval from " + data.confidence_interval.map(n => n.toFixed(2)).join(" to ")
          : "An interval requires at least four windows and a non-perfect correlation."}</p>
        <ResponsiveContainer height={250} width="100%">
          <ScatterChart margin={{ bottom: 20, right: 20 }}>
            <CartesianGrid strokeOpacity={0.35} />
            <XAxis type="number" dataKey="velocity" name="Sellouts/day" tickFormatter={v => v.toFixed(2)}
              label={{ value: "Variant sellouts per day", position: "bottom" }} />
            <YAxis type="number" dataKey="units" name="Units ordered" width={48} />
            <Tooltip formatter={value => Number(value).toFixed(2)} />
            <Scatter data={data.points} fill="#236451" />
          </ScatterChart>
        </ResponsiveContainer>
      </> : <p>{data.sample_size ? "We need variation in both sales and sellout rates across multiple windows."
        : "No matching windows yet. After syncing, we need demand or sellout signals for products tracked on your storefront."}</p>}
    </section>
    {data.groups.length > 0 && <section className="card p-6 space-y-4">
      <h2 className="font-semibold">Average units ordered by demand confidence</h2>
      <ResponsiveContainer height={240} width="100%">
        <BarChart data={data.groups}>
          <CartesianGrid vertical={false} strokeOpacity={0.35} />
          <XAxis dataKey="confidence" /><YAxis width={48} />
          <Tooltip formatter={value => Number(value).toFixed(1)} />
          <Bar dataKey="mean_units" name="Units ordered" fill="#236451" maxBarSize={82} radius={[5, 5, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
      <ul className="flex flex-wrap gap-5 text-sm">{data.groups.map(g =>
        <li key={g.confidence} className="capitalize">{g.confidence} · {g.mean_units.toFixed(1)} units (n={g.samples})</li>)}</ul>
      <p className="text-sm text-ink/70">Each point compares daily variant sellouts and total units ordered over the same 14 days. Windows for a product don’t overlap. This measures association, not forecast accuracy.</p>
    </section>}
  </div>;
}
