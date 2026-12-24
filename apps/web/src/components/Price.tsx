import type { ProductT } from "@/lib/api";
import { formatDate, formatPrice } from "@/lib/signals";

export function Price({ product: p }: { product: ProductT }) {
  if (p.price === null || p.price_max === null) return <>No price yet</>;
  const low = formatPrice(p.price, p.currency);
  return <>{p.price_max > p.price ? `${low} to ${formatPrice(p.price_max, p.currency)}` : low}</>;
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
