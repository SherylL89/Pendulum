"use client";

import { useApi } from "@/lib/useApi";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { type ProductT } from "@/lib/api";
import { formatDate } from "@/lib/signals";
import { Advertised, Price, variantLabel, PriceChange } from "@/components/Price";
import Swatch from "@/components/Swatch";

function CompareInner() {
  const params = useSearchParams();
  const ids = params.get("ids") || "";
  const anchor = params.get("from") === "matches" ? ids.split(",")[0] : "";
  const { data: products = [], failed } = useApi<ProductT[]>(
    ids ? `/products/compare?ids=${encodeURIComponent(ids)}` : null
  );

  const rows: [string, (p: ProductT) => React.ReactNode][] = [
    ["Store", (p) => p.source.replace("https://", "")],
    ["Brand", (p) => p.brand],
    ["Category", (p) => p.category],
    ["Market", (p) => p.market ?? "Unknown"],
    ["Observed", (p) => p.observed_on ? formatDate(p.observed_on) : "Unknown"],
    ["Starting variant", (p) => p.price_offer ? variantLabel(p.price_offer) : "—"],
    ["Price", (p) => <Price product={p} />],
    ["Price change", (p) => <PriceChange product={p} />],
    ["Advertised discount", (p) => p.exclusion ? "—" : <Advertised product={p} />],
    ["In stock", (p) => `${p.available} of ${p.variants} variants`],
    ["Material", (p) => p.material ?? "Unknown"],
    ["Color", (p) => p.color ?? "Unknown"],
    ["Published", (p) => (p.published_on ? formatDate(p.published_on) : "Unknown")],
  ];

  return (
    <div className="space-y-6">
      <div>
        <Link href={anchor ? "/matches?product_id=" + encodeURIComponent(anchor) : "/collections"}
          className="text-sm text-ink/50 hover:text-ink">← Back to {anchor ? "Style matches" : "Collection"}</Link>
        <h1 className="font-display text-4xl font-bold mt-2">Product Comparison</h1>
      </div>
      {failed ? (
        <p role="alert">Unable to load products.</p>
      ) : products.length === 0 ? (
        <p className="text-ink/50">Select 2–6 products in a collection, then hit Compare.</p>
      ) : (
        <div className="card overflow-x-auto">
          {products.some(p => p.exclusion || !p.market || p.market !== products[0].market || p.currency !== products[0].currency) &&
            <p className="px-4 pt-4 text-sm">Prices are shown separately. Comparing offers requires eligible stock and a matching known market and currency.</p>}
          <table className="w-full text-sm">
            <thead>
              <tr>
                <th className="p-4 text-left w-36" />
                {products.map((p) => (
                  <th key={p.id} className="p-4 text-left font-normal">
                    <Swatch hue={(p.id * 47) % 360} src={p.image_url} className="aspect-[4/5] w-36 mb-2" />
                    <div className="font-semibold">{p.name}</div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, fn]) => (
                <tr key={label} className="border-t border-ink/5">
                  <td className="p-4 text-ink/50 font-medium">{label}</td>
                  {products.map((p) => (
                    <td key={p.id} className="p-4">{fn(p)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function Compare() {
  return (
    <Suspense>
      <CompareInner />
    </Suspense>
  );
}
