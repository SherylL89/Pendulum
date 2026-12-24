"use client";

import { useParams } from "next/navigation";

import { useApi } from "@/lib/useApi";
import Link from "next/link";
import { type ProductT } from "@/lib/api";
import { formatDate, formatPrice, TYPE_LABEL } from "@/lib/signals";
import { Advertised, Price, PriceChange } from "@/components/Price";
import { ConfidenceChip } from "@/components/SignalEvidence";
import Swatch from "@/components/Swatch";
import PriceChart, { type Day } from "./chart";

type Variant = {
  id: number; size: string | null; color: string | null; sku: string | null; observed_on: string;
  available: boolean; price: number; compare_at_price: number | null; listed: boolean;
};
type Detail = ProductT & { variant_list: Variant[]; history: Day[] };

export default function ProductDetail() {
  const params = useParams<{ id: string }>();
  const { data: p, failed } = useApi<Detail>(`/products/${params.id}`);
  if (!failed && !p) return <p>Loading…</p>;
  if (!p) return <p role="alert">Unable to load data.</p>;

  const facts: [string, string | null][] = [
    ["Category", [p.category, p.subcategory].filter(Boolean).join(", ")],
    ["Brand", p.brand],
    ["Store", p.source.replace(/^https?:\/\//, "")],
    ["Material", p.material],
    ["Color", p.color],
    ["Print", p.print],
    ["Published", p.published_on && formatDate(p.published_on)],
    ["First seen", formatDate(p.first_seen_on)],
  ];
  return (
    <div className="space-y-8">
      <div>
        <Link href="/performance" className="text-sm text-ink/60 hover:text-ink">← Back to Performance</Link>
        <h1 className="font-display text-4xl font-bold mt-2">{p.name}</h1>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[360px_1fr] gap-8">
        <Swatch hue={(p.id * 47) % 360} src={p.image_url} className="aspect-[4/5] w-full" />
        <div className="space-y-4">
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <div className="text-2xl font-bold"><Price product={p} /></div>
            <PriceChange product={p} />
            {!p.exclusion && <div className="text-sm"><Advertised product={p} /></div>}
            {!p.exclusion && <Link href={`/matches?product_id=${p.id}`} className="btn">Find similar styles →</Link>}
            {p.change_since && <span className="text-sm text-ink/60">since {formatDate(p.change_since)}</span>}
          </div>
          {p.observed_on && (
            <p className="text-sm text-ink/60">
              {p.listed
                ? `${p.available} of ${p.variants} variants in stock on ${formatDate(p.observed_on)}`
                : `No longer listed by the store. Last seen ${formatDate(p.observed_on)}.`}
            </p>
          )}
          {p.signal && (
            <p className="flex flex-wrap items-center gap-2 text-sm">
              {TYPE_LABEL[p.signal.signal_type]} <ConfidenceChip value={p.signal.confidence} />
              <Link href={`/signals/${p.id}`} className="text-accentDark font-medium hover:underline">Show evidence</Link>
            </p>
          )}
          <dl className="grid grid-cols-[130px_1fr] gap-y-2 text-sm">
            {facts.filter(([, value]) => value).map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-ink/60">{label}</dt><dd>{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>

      <section className="card p-6">
        <h2 className="font-semibold mb-4">Sizes and colors · raw observations</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink/60">
              <tr>
                {["Size", "Color", "SKU", "Price", "Availability"].map((h) => <th key={h} className="py-2 pr-4 font-semibold">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {p.variant_list.map((v) => (
                <tr key={v.id} className="border-t border-ink/10">
                  <td className="py-2 pr-4">{v.size ?? "Not listed"}</td>
                  <td className="py-2 pr-4">{v.color ?? "Not listed"}</td>
                  <td className="py-2 pr-4 text-ink/60">{v.sku}</td>
                  <td className="py-2 pr-4 whitespace-nowrap">
                    {formatPrice(v.price, p.currency)}
                    {v.listed && v.available && v.price > 0 && v.compare_at_price !== null && v.compare_at_price > v.price && (
                      <s className="ml-2 text-ink/60">{formatPrice(v.compare_at_price, p.currency)}</s>
                    )}
                  </td>
                  <td className="py-2 pr-4">
                    {!v.listed ? `Last listed ${formatDate(v.observed_on)}` : v.available ? "In stock" : "Sold out"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card p-6">
        <h2 className="font-semibold mb-4">Eligible price history</h2>
        <PriceChart history={p.history} currency={p.currency} />
      </section>
    </div>
  );
}
