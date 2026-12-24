"use client";

import { useApi } from "@/lib/useApi";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { type ProductT } from "@/lib/api";
import { formatDate } from "@/lib/signals";
import { Advertised, Price, variantLabel, PriceChange } from "@/components/Price";
import Swatch from "@/components/Swatch";

type Compared = ProductT & { profile?: { attributes: Record<string, { value: string; field: string }> } | null };

function CompareInner() {
  const params = useSearchParams();
  const ids = params.get("ids") || "";
  const anchor = params.get("from") === "matches" ? ids.split(",")[0] : "";
  const back = "/matches?product_id=" + encodeURIComponent(anchor) +
    "&after=" + encodeURIComponent(params.get("after") || "0") +
    (params.get("return") === "markdowns" ? "&from=markdowns" : "");
  const { data: products = [], failed } = useApi<Compared[]>(
    ids ? `/products/compare?ids=${encodeURIComponent(ids)}` : null
  );

  const rows: [string, (p: Compared) => React.ReactNode][] = [
    ["Store", (p) => p.source.replace("https://", "")],
    ["Brand", (p) => p.brand],
    ["Category", (p) => p.category],
    ["Material", (p) => p.profile?.attributes.Material?.value ?? p.material ?? "Unknown"],
    ["Color", (p) => p.profile?.attributes.Color?.value ?? p.color ?? "Unknown"],
    ["Market", (p) => p.market ?? "Unknown"],
    ["Observed", (p) => p.observed_on ? formatDate(p.observed_on) : "Unknown"],
    ["Starting variant", (p) => p.price_offer ? variantLabel(p.price_offer) : "—"],
    ["Price", (p) => <Price product={p} />],
    ["Price change", (p) => <PriceChange product={p} />],
    ["Advertised discount", (p) => p.exclusion ? "—" : <Advertised product={p} />],
    ["In stock", (p) => `${p.available} of ${p.variants} variants`],
    ["Published", (p) => (p.published_on ? formatDate(p.published_on) : "Unknown")],
  ];

  return (
    <div className="space-y-6">
      <div>
        <Link href={anchor ? back : "/collections"}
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
          <table className={products.length === 2
            ? "w-full text-sm max-sm:table-fixed max-sm:text-xs max-sm:[overflow-wrap:anywhere] max-sm:[&_td]:p-2 max-sm:[&_th]:p-2"
            : "w-full text-sm"}>
            <thead>
              <tr>
                <th className="p-4 text-left sm:w-36" />
                {products.map((p) => (
                  <th key={p.id} className="p-4 text-left font-normal">
                    <Swatch hue={(p.id * 47) % 360} src={p.image_url} className={products.length === 2 ? "aspect-[4/5] w-full max-w-36 mb-2" : "aspect-[4/5] w-36 mb-2"} />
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
