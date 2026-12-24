"""Dashboard analytics: the watched catalog aggregated into market-level metrics.

Everything here is computed from complete collection runs. Where a metric needs
history we don't have yet (e.g. a quarter-over-quarter share change), it returns
null rather than a fabricated number.
"""

from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import case, Date, Integer, Numeric, Text, column, func, select, table
from sqlalchemy.orm import Session

from catalog import Listing, Period, now, run_ids
from models import ProductV2, Variant
from signals import CATEGORY

SHARE_DAYS = 90
MIN_PRODUCTS = 10  # below this, a change in share says nothing

daily_agg = table(
    "daily_source_category_agg",
    column("source_id", Integer), column("observed_on", Date), column("category", Text),
    column("product_count", Integer), column("avg_price", Numeric(10, 2)), column("markdown_pct", Numeric),
    column("new_products", Integer), column("delisted_products", Integer),
)

# Discount buckets shown in the Promotion widget
PROMO_TIERS = [
    ("No advertised discount", lambda d: d == 0),
    ("Up to 20% off", lambda d: 0 < d <= 20),
    ("20–40% off", lambda d: 20 < d <= 40),
    ("40–60% off", lambda d: 40 < d <= 60),
    ("60% off and above", lambda d: d > 60),
]


def _share(counter: Counter, limit: int | None = None) -> list[dict]:
    total = sum(counter.values())
    return [{"name": k, "count": v, "pct": round(v / total * 100, 2)} for k, v in counter.most_common(limit)]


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


def _add(total: int | None, value: int | None) -> int | None:
    """Null means unknown, so it only counts once something is known."""
    return total if value is None else (total or 0) + value


def category_trends(db: Session, listing: Listing) -> list[dict]:
    """Assortment per category across sources, and how it changed since each source's baseline.
    Only product counts are summed: average prices may be in different currencies."""
    period = listing.period
    out = defaultdict(lambda: {"count": 0, "marked_down": 0, "eligible": 0, "change": None, "new": None, "delisted": None})
    if not period.latest:
        return []
    start = min(r.observed_on for r in (*period.baseline.values(), *period.latest.values()))
    rows = db.execute(select(daily_agg).where(
        daily_agg.c.source_id.in_(list(period.latest)), daily_agg.c.observed_on >= start)).all()
    for r in rows:
        latest = period.latest[r.source_id].observed_on
        baseline = period.baseline.get(r.source_id)
        row = out[r.category]
        if r.observed_on == latest:
            row["count"] += r.product_count
            if baseline:
                row["change"] = _add(row["change"], r.product_count)
        if baseline and r.observed_on == baseline.observed_on:
            row["change"] = _add(row["change"], -r.product_count)
        if baseline and r.observed_on > baseline.observed_on:
            row["new"] = _add(row["new"], r.new_products)
            row["delisted"] = _add(row["delisted"], r.delisted_products)
    facts = listing.facts.c
    for category, count, discounted in db.execute(
        select(CATEGORY, func.count(facts.price), func.sum(case((facts.discount_pct > 0, 1), else_=0)))
        .select_from(listing.facts).join(ProductV2, ProductV2.id == facts.product_id).group_by(CATEGORY)
    ):
        out[category].update(eligible=count, marked_down=discounted)
    result = [{"category": name, "eligible": r["eligible"], "count": r["count"], "change": r["change"], "new": r["new"],
               "delisted": r["delisted"],
               "markdown_pct": round(r["marked_down"] / r["eligible"] * 100, 1) if r["eligible"] else None}
              for name, r in out.items() if r["count"] or r["change"] or r["delisted"]]
    return sorted(result, key=lambda r: (-r["count"], r["category"]))


class _ShareChange:
    """Share now against the share SHARE_DAYS or more ago, for the sources collected on both days."""

    def __init__(self, db: Session, listing: Listing, category: str | None):
        period = listing.period
        self.runs = {}
        for sid, runs in period.runs.items():
            old = [r for r in runs if r.observed_on <= period.latest[sid].observed_on - timedelta(days=SHARE_DAYS)]
            if old:
                self.runs[sid] = old[-1]
        self.now = self._products(db, {sid: period.latest[sid] for sid in self.runs}, category)
        self.then = self._products(db, self.runs, category)

    @staticmethod
    def _products(db: Session, runs: dict, category: str | None) -> list[ProductV2]:
        if not runs:
            return []
        seen = select(Variant.product_id).join(now, now.variant_id == Variant.id).where(now.run_id.in_(run_ids(runs)))
        q = select(CATEGORY.label("category"), ProductV2.normalized_material.label("material"),
                   ProductV2.normalized_print.label("print")).where(ProductV2.id.in_(seen))
        return db.execute(q.where(CATEGORY == category) if category else q).all()

    def __call__(self, attr: str, name: str, ignore: tuple = (None,)) -> float | None:
        shares = []
        for products in (self.now, self.then):
            values = [v for p in products if (v := getattr(p, attr)) not in ignore]
            if len(values) < MIN_PRODUCTS:
                return None
            shares.append(values.count(name) / len(values) * 100)
        return round(shares[0] - shares[1], 2)


def build(db: Session, sources, category: str | None = None) -> dict:
    listing = Listing(db, sources)
    query = listing.query.order_by(*listing.by_demand)
    products = listing.cards(query.where(CATEGORY == category) if category else query, include_evidence=False)
    total = len(products)
    if not total:
        return {"total": 0, "assortment": [], "colors": [], "materials": [], "styles": [],
                "prints": [], "sizes": [], "price_range": [], "promotion": [],
                "in_demand": [], "categories": [], "enriched_pct": 0}

    share_change = _ShareChange(db, listing, category)

    def count(attr: str, ignore: tuple = (None,)) -> Counter:
        return Counter(p[attr] for p in products if p[attr] not in ignore)

    def per_product(value) -> Counter:
        """How many products list each value among the variants of the latest runs."""
        q = (select(value, func.count(Variant.product_id.distinct())).select_from(now)
             .join(Variant, Variant.id == now.variant_id).join(ProductV2, ProductV2.id == Variant.product_id)
             .where(now.run_id.in_(run_ids(listing.period.latest)), value.is_not(None)).group_by(value))
        return Counter(dict(db.execute(q.where(CATEGORY == category) if category else q).all()))

    categories = count("category")
    assortment = _share(categories, 6)
    for row in assortment:
        row["change"] = share_change("category", row["name"])

    materials = _share(count("material"), 5)
    for row in materials:
        row["change"] = share_change("material", row["name"])

    plain = (None, "Solid", "Other")
    prints = _share(count("print", plain), 5)
    for row in prints:
        row["change"] = share_change("print", row["name"], plain)

    # Prices in different currencies cannot share a distribution.
    by_brand: dict[tuple, list[float]] = defaultdict(list)
    priced = [p for p in products if p["price"] is not None]
    for p in priced:
        by_brand[p["brand"], p["currency"], p["market"] or p["source"]].append(p["price"])
    price_range = [{"brand": brand, "currency": currency, "scope": scope, "count": len(prices), **_quantiles(prices)}
                   for (brand, currency, scope), prices in sorted(by_brand.items(), key=lambda kv: -len(kv[1]))[:6]]

    missing = sum(p["discount_pct"] is None for p in priced)
    promotion = [{"tier": "Comparison price unknown", "count": missing,
                  "pct": round(missing / len(priced) * 100, 1)}] if priced else []
    for label, test in PROMO_TIERS:
        n = sum(1 for p in priced if p["discount_pct"] is not None and test(p["discount_pct"]))
        promotion.append({"tier": label, "count": n, "pct": round(n / len(priced) * 100, 1) if priced else 0})

    return {
        "total": total,
        "assortment": assortment,
        # The normalized family ("Tangelo" is Orange); the feed's own names before enrichment.
        "colors": _share(count("color") or per_product(Variant.color), 8),
        "sizes": _share(per_product(Variant.size), 6),
        "materials": materials,
        "styles": _share(count("subcategory"), 5),
        "prints": prints,
        "price_range": price_range,
        "promotion": promotion,
        "in_demand": listing.cards(query.where(listing.signal.signal_type.is_not(None), CATEGORY == category if category else True).limit(10)),
        "categories": [{"name": k, "count": v} for k, v in categories.most_common()],
        "enriched_pct": round(db.scalar(select(func.count(ProductV2.id)).where(
            ProductV2.id.in_([p["id"] for p in products]), ProductV2.enriched)) / total * 100),
    }
