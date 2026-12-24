import type { ProductT, Offer } from "@/lib/api";
import { formatDate, formatPrice } from "@/lib/signals";

export function variantLabel(v: Offer) {
  return [v.color, v.size].filter(Boolean).join(" · ") || "Variant #" + v.variant_id;
}

export function Advertised({ product: p }: { product: Pick<ProductT, "discount_offer" | "discount_pct" | "currency"> }) {
  const offer = p.discount_offer;
  if (p.discount_pct == null) return <>Comparison price unknown</>;
  if (!offer || !offer.compare_at_price) return <>No advertised discount</>;
  return <>{p.discount_pct}% off · {variantLabel(offer)} · {formatPrice(offer.price, p.currency)} vs {formatPrice(offer.compare_at_price, p.currency)}</>;
}

export function Price({ product: p }: { product: ProductT }) {
  if (p.exclusion || p.price === null || p.price_max === null) return <>{p.exclusion || "No eligible price"}</>;
  const low = formatPrice(p.price, p.currency);
  return <>{p.price_max > p.price ? `${low} to ${formatPrice(p.price_max, p.currency)}` : low} {p.currency}
    {p.review_price && <span className="block text-xs text-amber-800">Review unusual price</span>}
  </>;
}

/** Null until the same variants were seen in two complete collections. */
export function PriceChange({ product: p }: { product: ProductT }) {
  if (p.change_pct === null || !p.change_since) return <span className="text-ink/60">No comparison yet</span>;
  if (p.change_pct === 0) return <span className="text-ink/60">Price unchanged</span>;
  const up = p.change_pct > 0;
  return (
    <span className={up ? "delta-up" : "delta-down"} title={`Price change since ${formatDate(p.change_since)}`}>
      {up ? "↑" : "↓"} {Math.abs(p.change_pct)}%
    </span>
  );
}
