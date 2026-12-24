"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Advertised, variantLabel } from "@/components/Price";
import type { ProductT } from "@/lib/api";
import Swatch from "@/components/Swatch";
import { formatDate, formatPrice } from "@/lib/signals";
import { useApi } from "@/lib/useApi";

type Item = Pick<ProductT, "market" | "price_offer" | "discount_offer" | "discount_pct" | "review_price"> & {
  id: number; name: string; source: string; brand: string | null; image_url: string;
  eligible_variants: number; observed_on: string; price: number; currency: string | null;
};
type Profile = {
  kind: string; field: string; path: string; shopify: string; category: string; category_id: number;
  attributes: Record<string, { value: string; field: string; term: string | null }>;
};
type Match = Item & {
  profile: Profile; delta: number | null; shared: string[]; differences: string[]; relationship: string;
};
type Results = {
  product: (Item & { profile: Profile | null }) | null; matches: Match[];
  next: number | null; checked: number; total?: number; reason?: string;
};

const store = (item: Item) => item.source.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
const field = (key: string) => key.replace(/_/g, " ");
const price = (item: Item) => formatPrice(item.price, item.currency) + " " + (item.currency || "· currency unknown");

function Pager({ next, pages, setPages }: {
  next?: number | null; pages: number[]; setPages: (pages: number[]) => void;
}) {
  if (!next && pages.length === 1) return null;
  return <div className="flex items-center justify-between gap-2 text-sm">
    <button className="btn disabled:opacity-40" disabled={pages.length === 1}
      onClick={() => setPages(pages.slice(0, -1))}>Previous</button>
    <span>Page {pages.length}</span>
    <button className="btn disabled:opacity-40" disabled={!next}
      onClick={() => next && setPages([...pages, next])}>Next</button>
  </div>;
}

function Picker({ id }: { id: string }) {
  const [input, setInput] = useState("");
  const [term, setTerm] = useState("");
  const [pages, setPages] = useState([0]);
  useEffect(() => {
    const timer = setTimeout(() => { setPages([0]); setTerm(input.trim()); }, 300);
    return () => clearTimeout(timer);
  }, [input]);
  const { data, failed, reload } = useApi<{ items: Item[]; next: number | null }>(
    "/matches/search?q=" + encodeURIComponent(term) + "&after=" + pages[pages.length - 1]
  );
  return <aside className="card min-w-0 self-start p-4 space-y-3 order-last lg:order-first">
    <label className="block font-bold">Choose a product
      <input type="search" className="field text-sm" placeholder="Name, brand, category or store"
        maxLength={100} value={input} onChange={e => setInput(e.target.value)} />
    </label>
    <div className="max-h-56 overflow-y-auto lg:max-h-[65vh] space-y-1 text-sm">
      {failed ? <button onClick={reload} className="btn">Retry search</button> :
        !data || input.trim() !== term ? <p role="status">Searching…</p> :
        !data.items.length ? <p className="py-3 text-ink/70">{term ? "No results. Try a shorter phrase." :
          <>No products from complete collections. <Link className="text-accent underline" href="/watchlists">Check watchlists</Link></>}</p> :
        data.items.map(item => <Link key={item.id} href={"/matches?product_id=" + item.id}
          scroll={false} aria-current={id === String(item.id) ? "page" : undefined}
          className="flex items-center gap-3 rounded-lg p-2 hover:bg-paper aria-[current=page]:bg-accent/10 aria-[current=page]:text-accent">
          <Swatch src={item.image_url} hue={item.id * 47 % 360} className="h-14 w-11 shrink-0" />
          <div className="min-w-0">
            <p className="truncate text-xs opacity-70">{store(item)}</p>
            <p className="font-bold line-clamp-2 break-words">{item.name}</p>
            <p className="text-xs">{price(item)} {item.review_price && "· Review unusual price"}</p>
          </div>
        </Link>)}
    </div>
    <Pager next={data?.next} pages={pages} setPages={setPages} />
  </aside>;
}

function Evidence({ profile }: { profile: Profile }) {
  return <details className="text-xs leading-5 text-ink/70">
    <summary className="cursor-pointer font-bold text-accent">Classification evidence</summary>
    <div className="mt-2 border-l-2 border-accent/20 pl-3">
      <p>{profile.kind} from {field(profile.field)}</p>
      <p>Shopify · {profile.path} ({profile.shopify})</p>
      <p>Fashionpedia · {profile.category} (#{profile.category_id})</p>
      {Object.entries(profile.attributes).map(([key, attr]) =>
        <p key={key}><b>{key}</b> · {attr.value} from {field(attr.field)}{attr.term && " · Fashionpedia " + attr.term}</p>)}
    </div>
  </details>;
}

function Product({ item, children }: { item: Item; children: React.ReactNode }) {
  return <article className="card flex items-start gap-4 p-4 sm:p-5">
    <Link href={"/product/" + item.id} aria-label={"View " + item.name} className="shrink-0">
      <Swatch src={item.image_url} hue={item.id * 47 % 360} className="w-20 sm:w-32 aspect-[4/5]" />
    </Link>
    <div className="min-w-0 flex-1 space-y-2 break-words text-sm">
      <p className="text-xs text-ink/65">{store(item)} {item.brand && "· " + item.brand} · {formatDate(item.observed_on)}</p>
      <Link href={"/product/" + item.id} className="block text-lg font-bold leading-tight hover:text-accent">{item.name} ↗</Link>
      <p className="text-xs text-ink/70">{item.eligible_variants} in-stock {item.eligible_variants === 1 ? "variant" : "variants"} with eligible prices · {item.market ?? "Market unknown"}</p>
      <p className="font-bold">From {price(item)} {item.price_offer && "· " + variantLabel(item.price_offer)}</p>
      {item.review_price && <p className="text-amber-800">Review unusual price</p>}
      {item.price_offer && <p className="text-xs"><Advertised product={item} /></p>}
      {children}
    </div>
  </article>;
}

function sale(item: Item) {
  return item.discount_pct == null ? "unknown" : item.discount_pct > 0 ? item.discount_pct + "% off" : "none shown";
}

function Difference({ base, item }: { base: Item; item: Match }) {
  if (item.delta === null) return <span className="text-ink/65">{!base.currency || !item.currency
    ? "Currency unknown" : base.currency !== item.currency ? "Different currencies" : !item.market || !base.market ? "Market unknown" : "Different markets"} · no comparison</span>;
  const amount = Math.abs(item.delta);
  return <span className="font-bold">{base.price === item.price ? "Same starting price" :
    (amount ? amount + "%" : "Under 0.1%") + (item.price > base.price ? " higher" : " lower")}</span>;
}

function Comparison({ id }: { id: string }) {
  const params = useSearchParams();
  const offset = Number(params.get("after"));
  const after = Number.isSafeInteger(offset) && offset >= 0 && offset < 2 ** 31 ? offset : 0;
  const origin = params.get("from") === "markdowns" ? "&from=markdowns" : "";
  const href = (offset: number) => "/matches?product_id=" + id + origin + "&after=" + offset;
  const { data, failed, reload } = useApi<Results>("/matches/" + id + "?after=" + after);
  if (failed) return <div role="alert">Couldn’t load matches. <button className="btn" onClick={reload}>Retry</button></div>;
  if (!data) return <p role="status">Checking other stores…</p>;
  const base = data.product;
  return <section className="min-w-0 space-y-4">
    {origin && <Link className="text-sm text-accent underline" href="/markdowns">← Back to markdowns</Link>}
    {base && <>
      <h2 className="font-bold text-xs uppercase tracking-widest text-accent">Selected product</h2>
      <Product item={base}>
        {base.profile && <>
          <div className="flex flex-wrap gap-1">
            <span className="chip bg-accent/10 font-bold text-accent">{base.profile.kind}</span>
            {Object.entries(base.profile.attributes).map(([key, attr]) =>
              <span key={key} className="chip">{key} · {attr.value}</span>)}
          </div>
          <Evidence profile={base.profile} />
        </>}
      </Product>
    </>}
    <div>
      <h2 className="font-display text-2xl font-bold">Ranked styles</h2>
      {data.checked > 0 && <p className="text-sm text-ink/65">Ranked results · {data.total} of {data.checked} eligible candidates checked across watched competitors.</p>}
    </div>
    {data.reason && <p className="card p-5 text-sm" role="status">{data.reason}</p>}
    {(after > 0 || data.next) && <nav aria-label="Ranked styles" className="flex items-center gap-4 text-sm">
      {after > 0 && <Link className="btn" href={href(Math.max(0, after - 12))}>Previous</Link>}
      {data.matches.length > 0 && <span>{after + 1}–{after + data.matches.length} of {data.total}</span>}
      {data.next && <Link className="btn" href={href(data.next)}>Next</Link>}
    </nav>}
    {base && data.matches.map(item => <Product key={item.id} item={item}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-md bg-accent/10 px-2 py-1 text-xs font-bold text-accent">{item.relationship}</span>
      </div>
      <p><b>Shared</b> · {item.profile.kind} · {item.shared.map(k => item.profile.attributes[k].value).join(" · ")}</p>
      {item.differences.map(k => <p className="text-ink/70" key={k}>{k} · {item.profile.attributes[k].value} vs {base.profile?.attributes[k].value}</p>)}
      {base.discount_pct !== item.discount_pct && <p className="text-amber-800">Advertised discount · {sale(item)} here, {sale(base)} for the selected product</p>}
      <p><Difference base={base} item={item} /></p>
      <Evidence profile={item.profile} />
      <Link className="inline-block font-bold text-accent hover:underline" href={"/compare?from=matches&ids=" + base.id + "," + item.id + "&after=" + after + (origin ? "&return=markdowns" : "")}>Compare details →</Link>
    </Product>)}
  </section>;
}

function Workspace() {
  const id = useSearchParams().get("product_id") || "";
  return <div className="space-y-6">
    <header className="space-y-2">
      <h1 className="font-display text-4xl font-bold">Style matches</h1>
      <p className="text-ink/70">Compare garments across active watchlists using each store’s latest complete collection.</p>
      <details className="max-w-3xl text-sm text-ink/70">
        <summary className="cursor-pointer font-bold text-accent">How matching works</summary>
        <p className="mt-2">We look for the same garment and at least one shared feature beyond color or audience in titles, categories and normalized fields. Conflicting cuts, fits, lengths, rises, styles, audiences or sleeve lengths rule out a match. Comparable styles share at least two such features with no known disagreements. Weak alternatives have less evidence or differ in details such as fabric. Text cannot verify product identity.</p>
        <p className="mt-2">Prices use the lowest available positive offer from a complete collection within 26 hours. Gaps require a matching known market and currency. The advertised discount may apply to a different size.</p>
        <p className="mt-2">English text rules adapted from <a className="underline" href="https://github.com/Shopify/product-taxonomy/tree/v2026-08">Shopify taxonomy 2026-08</a> and the <a className="underline" href="https://fashionpedia.github.io/home/index.html">Fashionpedia Consortium ontology</a> (Jia et al., 2020, <a className="underline" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>). Product photos don’t affect matches.</p>
      </details>
    </header>
    <div className="grid gap-6 lg:grid-cols-[19rem_minmax(0,1fr)]">
      <Picker id={id} />
      {/^[1-9]\d{0,9}$/.test(id) ? <Comparison key={id} id={id} /> :
        <div className="card self-start px-6 py-16 text-center">
          <h2 className="font-display text-2xl font-bold">{id ? "Invalid product link" : "Choose a starting style"}</h2>
          <p className="mx-auto mt-2 max-w-md text-ink/65">Select a product to see shared features, differences and starting prices at other stores. Try a specific style like “midi dress” or “wide leg”.</p>
        </div>}
    </div>
  </div>;
}

export default function Matches() {
  return <Suspense fallback={<p>Loading styles…</p>}><Workspace /></Suspense>;
}
