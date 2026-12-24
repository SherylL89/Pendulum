"""Products as the API shows them: v2 rows plus what complete collection runs observed.

Lists hold what each source's latest complete run contained. A product looked up by ID keeps
its last observation after it leaves the feed. Prices are in the source's own currency."""

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import and_, case, cast, func, null, select
from sqlalchemy.orm import Session, aliased, defer

from freshness import as_utc
from pricing import fresh_since, CURRENCIES, discount, eligible, evidence, market, offer_price, percentage
from derived import demand_signals
from fashion_rules import classify
from models import ProductV2, Source, SourceRun, Variant, VariantSnapshot
from signals import _rank

CHANGE_DAYS = 7
SIGNAL_DAYS = 14

now, then = aliased(VariantSnapshot), aliased(VariantSnapshot)
MARKDOWN = discount(now)


class Period:
    """Per source: the latest complete run, and the first one up to `days` before it.
    A source with a single complete run in that time has no baseline to compare with."""

    def __init__(self, db: Session, sources, days: int = CHANGE_DAYS):
        runs = defaultdict(list)
        for r in db.execute(select(SourceRun.id, SourceRun.source_id, SourceRun.observed_on, SourceRun.completed_at)
                            .where(SourceRun.source_id.in_(sources), SourceRun.complete)
                            .order_by(SourceRun.observed_on)):
            runs[r.source_id].append(r)
        self.runs = runs
        self.latest = {sid: rows[-1] for sid, rows in runs.items()}
        cutoff = fresh_since()
        self.stale = {sid for sid, r in self.latest.items()
                      if not r.completed_at or as_utc(r.completed_at) < cutoff}
        self.coverage = {"complete_sources": len(self.latest), "stale_sources": len(self.stale)}
        self.baseline = {}
        for sid, rows in runs.items():
            first = next(r for r in rows if r.observed_on >= rows[-1].observed_on - timedelta(days=days))
            if first is not rows[-1]:
                self.baseline[sid] = first

    @property
    def observed_on(self) -> date | None:
        return max((r.observed_on for r in self.latest.values()), default=None)

    @property
    def since(self) -> date | None:
        return min((r.observed_on for r in self.baseline.values()), default=None)


def run_ids(runs: dict) -> list[int]:
    return [r.id for r in runs.values()]


def _facts(period: Period, product_ids=None):
    """One row per product. The change compares only variants observed on both days."""
    # Retain historical rows and raw listing counts when a store falls behind.
    live = Source.id.not_in(period.stale) if period.stale else True
    price = case((live, offer_price(now)))
    # Avoid a second snapshot join when no store has a comparable date.
    if period.baseline:
        paired = and_(live, eligible(now), eligible(then))
        current_value = func.sum(case((paired, now.price)))
        previous_value = func.sum(case((paired, then.price)))
    else:
        current_value = previous_value = cast(null(), now.price.type)
    q = (select(Variant.product_id, func.max(now.observed_on).label("observed_on"),
                func.min(price).label("price"), func.max(price).label("price_max"),
                func.count(now.id).label("variants"),
                func.sum(case((now.available, 1), else_=0)).label("available"),
                func.max(case((live, MARKDOWN))).label("discount_pct"),
                # Reconcile the original feed flag separately from eligible discounts.
                func.max(case((now.compare_at_price > now.price, 1), else_=0)).label("raw_advertised"),
                func.min(now.feed_position).label("feed_position"),
                current_value.label("price_now"),
                previous_value.label("price_then"))
         .select_from(now).join(Variant, Variant.id == now.variant_id)
         .join(ProductV2, ProductV2.id == Variant.product_id)
         .join(Source, Source.id == ProductV2.source_id)
         .group_by(Variant.product_id))
    if period.baseline:
        q = q.outerjoin(then, and_(then.variant_id == now.variant_id,
                                  then.run_id.in_(run_ids(period.baseline)),
                                  then.observed_on < now.observed_on))
    if product_ids is None:
        return q.where(now.run_id.in_(run_ids(period.latest))).subquery()
    last = (select(Variant.product_id, func.max(VariantSnapshot.observed_on).label("observed_on"))
            .join(VariantSnapshot, VariantSnapshot.variant_id == Variant.id)
            .join(SourceRun, SourceRun.id == VariantSnapshot.run_id)
            .where(Variant.product_id.in_(product_ids), SourceRun.complete)
            .group_by(Variant.product_id).subquery())
    return q.join(last, and_(last.c.product_id == Variant.product_id,
                             last.c.observed_on == now.observed_on)).subquery()


def offer_details(db: Session, ids, runs) -> dict:
    """Load price and discount evidence for a page, pinned to the same runs as its rows."""
    if not ids:
        return {}
    offers = defaultdict(list)
    for v in db.execute(
        select(Variant.product_id, Variant.id, Variant.size, Variant.color, now.price,
               now.compare_at_price, MARKDOWN.label("discount"))
        .select_from(now).join(Variant, Variant.id == now.variant_id)
        .join(ProductV2, ProductV2.id == Variant.product_id)
        .join(Source, Source.id == ProductV2.source_id)
        .where(Variant.product_id.in_(ids), now.run_id.in_(runs), eligible(now))
        .order_by(now.price, Variant.id)
    ):
        offers[v.product_id].append(v)
    result = {}
    for pid, variants in offers.items():
        low, high = variants[0], variants[-1]
        sale = max(variants, key=lambda v: v.discount if v.discount is not None else -1)
        result[pid] = {
            "price": low.price, "price_offer": evidence(low), "eligible_variants": len(variants),
            "discount_pct": percentage(sale.discount),
            "discount_offer": evidence(sale) if sale.discount else None,
            # Advisory flags, never removed from the eligible denominator.
            "review_price": low.price <= 1 or high.price >= low.price * 10 or (sale.discount or 0) >= 90,
        }
    return result


class Listing:
    """`query` selects products to filter, order and page; `cards` runs and serializes it."""

    def __init__(self, db: Session, sources, days: int = CHANGE_DAYS, product_ids=None):
        self.db = db
        self.period = Period(db, sources, days)
        self.facts = facts = _facts(self.period, product_ids)
        recent = select(
            demand_signals.c.product_id, demand_signals.c.signal_type, demand_signals.c.confidence,
            demand_signals.c.observed_on, func.row_number().over(
                partition_by=demand_signals.c.product_id,
                order_by=(_rank(demand_signals.c.confidence), demand_signals.c.observed_on.desc(),
                          demand_signals.c.signal_type)).label("position"),
        ).where(demand_signals.c.source_id.in_(sources), demand_signals.c.signal_type.in_(("demand", "sellout")),
                demand_signals.c.observed_on > (self.period.observed_on or date.min) - timedelta(days=SIGNAL_DAYS)
                if self.period.observed_on else False).subquery()
        self.signal = s = recent.c
        self.query = (
            select(ProductV2, Source, *[c for c in facts.c if c.name != "product_id"],
                   s.signal_type, s.confidence, s.observed_on.label("signal_on"))
            .options(defer(ProductV2.enrichment_inputs))
            .join(Source, Source.id == ProductV2.source_id)
            .join(facts, facts.c.product_id == ProductV2.id, isouter=product_ids is not None)
            .outerjoin(recent, and_(s.product_id == ProductV2.id, s.position == 1)))
        if product_ids is not None:
            self.query = self.query.where(ProductV2.id.in_(product_ids))
        self.by_demand = (func.coalesce(_rank(s.confidence), 3), s.observed_on.desc(),
                          func.coalesce(facts.c.feed_position, 1_000_000), ProductV2.id)

    def cards(self, query=None, *, include_evidence=True, include_profile=False) -> list[dict]:
        rows = self.db.execute(self.query if query is None else query).all()
        ids = [r.ProductV2.id for r in rows if r.price is not None] if include_evidence else []
        offers = offer_details(self.db, ids, run_ids(self.period.latest))
        cards = [self._card(r, offers.get(r.ProductV2.id, {})) for r in rows]
        if include_profile:
            for card, row in zip(cards, rows):
                card["profile"] = classify(row.ProductV2)
        return cards

    def _card(self, r, offers) -> dict:
        p, latest, baseline = r.ProductV2, self.period.latest.get(r.Source.id), self.period.baseline.get(r.Source.id)
        listed = bool(latest and r.observed_on == latest.observed_on)
        changed = listed and r.price_then and baseline
        reason = None
        if not listed:
            reason = "No longer listed"
        elif r.Source.id in self.period.stale:
            reason = "Stale collection"
        elif not r.available:
            reason = "Sold out"
        elif r.price is None:
            reason = "Unknown currency" if r.Source.currency not in CURRENCIES else "Invalid price"
        review = offers.get("review_price", False) or bool(
            changed and (r.price_now >= 10 * r.price_then or r.price_then >= 10 * r.price_now))
        return {
            "id": p.id, "name": p.title, "brand": p.vendor or "", "source": r.Source.canonical_url,
            "currency": r.Source.currency if r.Source.currency in CURRENCIES else None,
            "category": p.normalized_category or "Uncategorized", "subcategory": p.normalized_subcategory,
            "material": p.normalized_material, "color": p.normalized_color, "print": p.normalized_print,
            "image_url": p.image_url or "",
            "published_on": p.published_at and p.published_at.date(), "first_seen_on": p.first_seen_at.date(),
            "price": money(r.price), "price_max": money(r.price_max),
            "market": market(r.Source.canonical_url), "exclusion": reason, "review_price": review,
            "price_offer": offers.get("price_offer"),
            "discount_offer": offers.get("discount_offer"),
            "discount_pct": percentage(r.discount_pct),
            "change_pct": round((float(r.price_now) / float(r.price_then) - 1) * 100, 2) if changed else None,
            "change_since": baseline.observed_on if changed else None,
            "variants": r.variants or 0, "available": r.available or 0,
            "observed_on": r.observed_on,
            "listed": listed,
            "signal": r.signal_type and {
                "signal_type": r.signal_type, "confidence": r.confidence, "observed_on": r.signal_on},
        }


def money(value) -> float | None:
    return None if value is None else float(value)


def by_ids(db: Session, ids: list[int]) -> list[dict]:
    """In the order asked for. Market data is shared, so this is not limited to a watchlist."""
    if not ids:
        return []
    sources = select(ProductV2.source_id).where(ProductV2.id.in_(ids))
    cards = {c["id"]: c for c in Listing(db, sources, product_ids=ids).cards(include_profile=True)}
    return [cards[i] for i in ids if i in cards]


def variants(db: Session, product_id: int) -> list[dict]:
    """Every variant ever seen, with its last complete observation."""
    seen = (select(now.variant_id, now.observed_on, now.available, now.price, now.compare_at_price,
                   func.row_number().over(partition_by=now.variant_id,
                                          order_by=now.observed_on.desc()).label("recency"))
            .join(Variant, Variant.id == now.variant_id).join(SourceRun, SourceRun.id == now.run_id)
            .where(Variant.product_id == product_id, SourceRun.complete).subquery())
    latest_on = (select(func.max(SourceRun.observed_on)).join(ProductV2, ProductV2.source_id == SourceRun.source_id)
                 .where(ProductV2.id == product_id, SourceRun.complete).scalar_subquery())
    rows = db.execute(
        select(Variant.id, Variant.size, Variant.color, Variant.sku, seen.c.observed_on, seen.c.available,
               seen.c.price, seen.c.compare_at_price, (seen.c.observed_on == latest_on).label("listed"))
        .join(seen, and_(seen.c.variant_id == Variant.id, seen.c.recency == 1))
        .order_by(Variant.color, Variant.id))
    return [{**r, "price": money(r["price"]), "compare_at_price": money(r["compare_at_price"]),
             "available": bool(r["available"]), "listed": bool(r["listed"])} for r in rows.mappings()]


def history(db: Session, product_id: int, since: date | None = None) -> list[dict]:
    """Daily variant snapshots aggregated to the product. Days without a complete run are absent."""
    q = (select(now.observed_on.label("date"), func.min(offer_price(now)).label("price_min"),
                func.max(offer_price(now)).label("price_max"), func.max(MARKDOWN).label("discount_pct"),
                func.count(now.id).label("variants"),
                func.sum(case((now.available, 1), else_=0)).label("available"))
         .select_from(now).join(Variant, Variant.id == now.variant_id)
         .join(ProductV2, ProductV2.id == Variant.product_id)
         .join(Source, Source.id == ProductV2.source_id)
         .join(SourceRun, SourceRun.id == now.run_id)
         .where(Variant.product_id == product_id, SourceRun.complete)
         .group_by(now.observed_on).order_by(now.observed_on))
    if since:
        q = q.where(now.observed_on >= since)
    return [{**r, "price_min": money(r["price_min"]), "price_max": money(r["price_max"]),
             "discount_pct": percentage(r["discount_pct"])} for r in db.execute(q).mappings()]
