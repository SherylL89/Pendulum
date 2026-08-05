"""Dashboard analytics — aggregates the scraped catalog into market-level metrics.

Everything here is computed from data we actually hold. Where a metric needs
history we don't have yet (e.g. quarter-over-quarter share change on day one),
it returns null rather than a fabricated number.
"""

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Product

# Discount buckets shown in the Promotion widget
PROMO_TIERS = [
    ("Full price", lambda d: d <= 0),
    ("Up to 20% off", lambda d: 0 < d <= 20),
    ("20–40% off", lambda d: 20 < d <= 40),
    ("40–60% off", lambda d: 40 < d <= 60),
    ("60% off and above", lambda d: d > 60),
]


def _share(counter: Counter, total: int, limit: int | None = None) -> list[dict]:
    items = counter.most_common(limit)
    return [{"name": k or "Unspecified", "count": v, "pct": round(v / total * 100, 2)}
            for k, v in items if total]


def _quantiles(values: list[float]) -> dict | None:
    """Five-number summary for the price-range box plot."""
    if not values:
        return None
    s = sorted(values)
    n = len(s)

    def q(frac: float) -> float:
        if n == 1:
            return s[0]
        pos = frac * (n - 1)
        lo = int(pos)
        hi = min(lo + 1, n - 1)
        return s[lo] + (s[hi] - s[lo]) * (pos - lo)

    return {"min": round(s[0]), "q1": round(q(0.25)), "median": round(q(0.5)),
            "q3": round(q(0.75)), "max": round(s[-1])}


def build(db: Session, category: str | None = None, window_days: int = 90) -> dict:
    q = select(Product)
    if category:
        q = q.where(Product.category == category)
    products = db.scalars(q).all()
    total = len(products)

    if not total:
        return {"total": 0, "assortment": [], "colors": [], "materials": [], "styles": [],
                "prints": [], "sizes": [], "price_range": [], "promotion": [],
                "best_sellers": [], "categories": []}

    cutoff = (datetime.utcnow() - timedelta(days=window_days)).date().isoformat()
    established = [p for p in products if (p.launch_date or "") < cutoff]

    def share_change(attr: str, key: str) -> float | None:
        """Share now vs share among products first seen before the window.
        None when we lack the history to say anything honest."""
        if len(established) < 10:
            return None
        now_ct = Counter(getattr(p, attr) or "" for p in products)
        then_ct = Counter(getattr(p, attr) or "" for p in established)
        now_pct = now_ct[key] / total * 100
        then_pct = then_ct[key] / len(established) * 100
        return round(now_pct - then_pct, 2)

    # ── Assortment (subcategory mix) ──
    sub_ct = Counter((p.subcategory or "Other") for p in products)
    assortment = _share(sub_ct, total, 6)
    for row in assortment:
        row["qoq"] = share_change("subcategory", row["name"] if row["name"] != "Unspecified" else "")

    # ── Colors ──
    # Prefer the normalised family (enrichment maps "Tangelo" -> Orange and drops
    # print names like "Superbloom"); fall back to raw feed values pre-enrichment.
    color_ct: Counter = Counter(p.color_family for p in products if p.color_family)
    if not color_ct:
        for p in products:
            for c in (p.attrs or {}).get("colors", []) or []:
                color_ct[c] += 1
    colors = _share(color_ct, sum(color_ct.values()) or 1, 8)

    # ── Sizes ──
    size_ct: Counter = Counter()
    for p in products:
        for s in (p.attrs or {}).get("sizes", []) or []:
            size_ct[s] += 1
    sizes = _share(size_ct, sum(size_ct.values()) or 1, 6)

    # ── Materials / Styles / Prints (AI-enriched) ──
    mat_ct = Counter(p.material for p in products if p.material)
    materials = _share(mat_ct, sum(mat_ct.values()) or 1, 5)
    for row in materials:
        row["change"] = share_change("material", row["name"])

    style_ct = Counter(p.style for p in products if p.style)
    styles = _share(style_ct, sum(style_ct.values()) or 1, 5)

    print_ct = Counter(p.print_pattern for p in products if p.print_pattern and p.print_pattern != "Solid")
    prints = _share(print_ct, sum(print_ct.values()) or 1, 5)
    for row in prints:
        row["change"] = share_change("print_pattern", row["name"])

    # ── Price range by brand (box plot) ──
    by_brand: dict[str, list[float]] = defaultdict(list)
    for p in products:
        by_brand[p.brand].append(p.price)
    price_range = []
    for brand, vals in sorted(by_brand.items(), key=lambda kv: -len(kv[1]))[:6]:
        stats = _quantiles(vals)
        if stats:
            price_range.append({"brand": brand, "count": len(vals), **stats})

    # ── Promotion depth ──
    promotion = []
    for label, test in PROMO_TIERS:
        n = sum(1 for p in products if test(p.discount_pct or 0))
        promotion.append({"tier": label, "count": n, "pct": round(n / total * 100, 1)})

    # ── Best sellers (inferred demand, not sales) ──
    ranked = sorted(products, key=lambda p: (-(p.demand_score or 0), p.feed_position or 0))[:10]
    best_sellers = [{
        "id": p.id, "name": p.name, "brand": p.brand, "price": p.price,
        "image_url": p.image_url or "", "image_hue": p.image_hue,
        "change_pct": p.change_pct, "demand_score": p.demand_score or 0,
        "sold_out_ratio": p.sold_out_ratio or 0,
    } for p in ranked]

    cat_ct = Counter(p.category for p in products)

    return {
        "total": total,
        "assortment": assortment,
        "colors": colors,
        "sizes": sizes,
        "materials": materials,
        "styles": styles,
        "prints": prints,
        "price_range": price_range,
        "promotion": promotion,
        "best_sellers": best_sellers,
        "categories": [{"name": k, "count": v} for k, v in cat_ct.most_common()],
        "enriched_pct": round(sum(1 for p in products if p.enriched) / total * 100),
    }
