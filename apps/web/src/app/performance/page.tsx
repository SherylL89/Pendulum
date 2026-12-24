"use client";

import { useApi } from "@/lib/useApi";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, json, type ProductT, type Tracking } from "@/lib/api";
import ProductCard from "@/components/ProductCard";

const PAGE = 60;
const SORTS = [
  { key: "demand", label: "Strongest demand signal" },
  { key: "newest", label: "Newest arrival" },
  { key: "markdown", label: "Largest markdown" },
];

const COLORS = ["Black", "White", "Beige", "Brown", "Blue", "Green", "Red", "Pink"];
const MATERIALS = ["Leather", "Cotton", "Linen", "Silk", "Wool", "Denim"];

type ProductList = { tracking: Tracking; total: number; categories: string[]; brands: string[]; items: ProductT[] };

export default function Performance() {
  const [sort, setSort] = useState("demand");
  const [category, setCategory] = useState<string>("");
  const [brand, setBrand] = useState("");
  const [color, setColor] = useState("");
  const [material, setMaterial] = useState("");
  const [allListings, setAllListings] = useState(false);
  const [priceMax, setPriceMax] = useState("");
  const [showFilters, setShowFilters] = useState(false);

  const [toast, setToast] = useState("");
  const [offset, setOffset] = useState(0);
  const [choices, setChoices] = useState<{ categories: string[]; brands: string[] }>({ categories: [], brands: [] });

  const q = new URLSearchParams();
  if (category) q.set("category", category);
  if (brand) q.set("brand", brand);
  if (color) q.set("color", color);
  if (material) q.set("material", material);
  if (allListings) q.set("all_listings", "true");
  if (priceMax) q.set("price_max", priceMax);
  q.set("sort", sort);
  q.set("limit", String(PAGE));
  q.set("offset", String(offset));
  const { data, failed } = useApi<ProductList>(`/products?${q}`);
  useEffect(() => setOffset(0), [sort, category, brand, color, material, priceMax, allListings]);
  // Kept while the next list loads, so the selects do not lose their options.
  useEffect(() => {
    if (data) setChoices({ categories: data.categories, brands: data.brands });
  }, [data]);

  async function collect(p: ProductT) {
    try {
      const [first] = await api<{ id: number; name: string }[]>("/collections");
      const target = first ?? await api<{ id: number }>("/collections", json({ name: "My collection" }));
      await api(`/collections/${target.id}/collect`, json({ product_id: p.id }));
      setToast(`Added “${p.name}” to ${first?.name ?? "My collection"}`);
    } catch {
      setToast(`Could not add “${p.name}”. Please try again.`);
    }
    setTimeout(() => setToast(""), 3000);
  }

  return (
    <div className="space-y-6">
      <h1 className="font-display text-4xl font-bold">Performance</h1>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-1">
          {SORTS.map((s) => (
            <button
              key={s.key}
              onClick={() => setSort(s.key)}
              className={`px-3 py-1.5 rounded-lg border text-sm ${sort === s.key ? "bg-ink text-white border-ink" : "border-ink/15 hover:bg-ink/5"}`}
            >
              {s.label}
            </button>
          ))}
        </div>
        <select
          aria-label="Category"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          className="ml-auto border border-ink/15 rounded-lg px-3 py-1.5 text-sm bg-white"
        >
          <option value="">All categories</option>
          {choices.categories.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <select
          aria-label="Brand"
          value={brand}
          onChange={(e) => setBrand(e.target.value)}
          className="border border-ink/15 rounded-lg px-3 py-1.5 text-sm bg-white max-w-48"
        >
          <option value="">All brands</option>
          {choices.brands.map((b) => <option key={b}>{b}</option>)}
        </select>
        <button onClick={() => setShowFilters(!showFilters)} className="btn !py-1.5">
          More filters {(color || material || priceMax) && "•"}
        </button>
      </div>

      {showFilters && (
        <div className="card p-5 flex flex-wrap gap-6">
          <div>
            <div className="text-xs uppercase tracking-wide text-ink/40 font-semibold mb-2">Color</div>
            <div className="flex gap-1.5 flex-wrap">
              {COLORS.map((c) => (
                <button key={c} onClick={() => setColor(color === c ? "" : c)}
                  className={`chip ${color === c ? "bg-ink text-white border-ink" : "hover:border-ink"}`}>{c}</button>
              ))}
            </div>
          </div>
          <div>
            <div className="text-xs uppercase tracking-wide text-ink/40 font-semibold mb-2">Material</div>
            <div className="flex gap-1.5 flex-wrap">
              {MATERIALS.map((m) => (
                <button key={m} onClick={() => setMaterial(material === m ? "" : m)}
                  className={`chip ${material === m ? "bg-ink text-white border-ink" : "hover:border-ink"}`}>{m}</button>
              ))}
            </div>
          </div>
          <div>
            <div className="text-xs uppercase tracking-wide text-ink/40 font-semibold mb-2">Max price</div>
            <input value={priceMax} onChange={(e) => setPriceMax(e.target.value.replace(/\D/g, ""))}
              placeholder="e.g. 500" className="border border-ink/15 rounded-lg px-3 py-1.5 text-sm w-28 bg-white" />
          </div>
          <button onClick={() => { setColor(""); setMaterial(""); setPriceMax(""); }}
            className="text-sm text-ink/40 hover:text-ink self-end">Clear all</button>
        </div>
      )}

      {failed && <p role="alert">Unable to load data.</p>}
      {!data && !failed && <p>Loading…</p>}
      <label className="block text-sm">
        <input type="checkbox" checked={allListings} onChange={e => setAllListings(e.target.checked)} /> Show all listings
        <span className="block text-xs text-ink/60">Benchmarks use available variants with positive prices in a known currency. Open details for raw observations.</span>
      </label>
      {data && data.total === 0 && (
        <div className="card p-8 text-sm">
          {data.tracking.sources === 0 ? (
            <p>
              You are not tracking any stores yet.{" "}
              <Link href="/onboarding" className="text-accentDark font-medium hover:underline">Add competitor stores</Link>
            </p>
          ) : data.tracking.complete_days === 0 ? (
            <div className="space-y-3">
              <h2 className="text-lg font-semibold">Collect your first product range</h2>
              <p>Refresh your watchlist to see product images, prices, markdowns and available variants.</p>
              <Link className="btn" href="/dashboard">Go to dashboard →</Link>
              <div className="border-t border-ink/10 pt-4 flex flex-wrap gap-3 items-center"><span className="chip">Sample product</span><strong>Silk midi dress</strong><s>$240</s>$168 · 30% off · 4 of 6 variants available</div>
            </div>
          ) : (
            <p>No products match these filters.</p>
          )}
        </div>
      )}
      <div className="grid grid-cols-3 gap-4">
        {data?.items.map((p) => (
          <ProductCard key={p.id} product={p} onCollect={() => collect(p)} />
        ))}
      </div>

      {data && data.total > PAGE && (
        <div className="flex items-center gap-3 text-sm">
          <button disabled={offset === 0} onClick={() => setOffset(offset - PAGE)} className="btn !py-1.5 disabled:opacity-40 disabled:pointer-events-none">Previous</button>
          <span>{offset + 1} to {offset + data.items.length} of {data.total}</span>
          <button disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)} className="btn !py-1.5 disabled:opacity-40 disabled:pointer-events-none">Next</button>
        </div>
      )}

      {toast && (
        <div className="fixed bottom-6 right-6 bg-ink text-white px-4 py-2 rounded-lg text-sm shadow-lg">{toast}</div>
      )}
    </div>
  );
}
