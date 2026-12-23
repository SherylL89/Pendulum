"use client";

import { useApi } from "@/lib/useApi";
import Link from "next/link";
import { type ProductT } from "@/lib/api";
import Swatch from "@/components/Swatch";
import PriceChart from "./chart";

type Detail = ProductT & {
  history: { date: string; brand_price: number; retailer_price: number; promo: string }[];
};

export default function ProductDetail({ params }: { params: { id: string } }) {
  const { data: p, failed } = useApi<Detail>(`/products/${params.id}`);
  if (!failed && !p) return <p>Loading…</p>;
  if (!p) return <p role="alert">Unable to load data.</p>;

  const up = p.change_pct >= 0;
  return (
    <div className="space-y-8">
      <div>
        <Link href="/performance" className="text-sm text-ink/50 hover:text-ink">← Back to Performance</Link>
        <h1 className="font-display text-4xl font-bold mt-2">Product Detail</h1>
      </div>

      <div className="grid grid-cols-[360px_1fr] gap-8">
        <Swatch hue={p.image_hue} className="aspect-[4/5]" />
        <div className="space-y-4">
          <div className="flex items-center gap-3">
            <span className="text-sm text-ink/50">Performance change</span>
            <span className={`text-2xl ${up ? "delta-up" : "delta-down"}`}>{up ? "↑" : "↓"} {Math.abs(p.change_pct)}%</span>
          </div>
          <div className="flex items-baseline justify-between">
            <h2 className="text-2xl font-semibold">{p.name}</h2>
            <div className="text-2xl font-bold">${p.price.toLocaleString()}</div>
          </div>
          <dl className="grid grid-cols-[130px_1fr] gap-y-2 text-sm">
            <dt className="text-ink/50">Category</dt><dd>{p.category}</dd>
            <dt className="text-ink/50">Brand</dt><dd>{p.brand}</dd>
            {p.retailer && (<><dt className="text-ink/50">Retailer</dt><dd>{p.retailer}</dd></>)}
            <dt className="text-ink/50">Size</dt><dd>{String(p.attrs?.size ?? "—")}</dd>
            <dt className="text-ink/50">Material</dt><dd>{String(p.attrs?.material ?? "—")}</dd>
            <dt className="text-ink/50">Launch date</dt><dd>{p.launch_date}</dd>
          </dl>
        </div>
      </div>

      <section className="card p-6">
        <h3 className="font-semibold mb-4">History price & promotion</h3>
        <PriceChart history={p.history} />
      </section>
    </div>
  );
}
