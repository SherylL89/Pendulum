"""Products as the API shows them: v2 rows plus what complete collection runs observed.

Lists hold what each source's latest complete run contained. A product looked up by ID keeps
its last observation after it leaves the feed. Prices are in the source's own currency."""

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session, aliased, defer

from derived import demand_signals
from models import ProductV2, Source, SourceRun, Variant, VariantSnapshot
from signals import UNKNOWN_CURRENCY, _rank

CHANGE_DAYS = 7
SIGNAL_DAYS = 14

now, then = aliased(VariantSnapshot), aliased(VariantSnapshot)
MARKDOWN = case((now.compare_at_price > now.price, 100.0 - 100.0 * now.price / now.compare_at_price), else_=0)


class Period:
    """Per source: the latest complete run, and the first one up to `days` before it.
    A source with a single complete run in that time has no baseline to compare with."""

    def __init__(self, db: Session, sources, days: int = CHANGE_DAYS):
        runs = defaultdict(list)
        for r in db.execute(select(SourceRun.id, SourceRun.source_id, SourceRun.observed_on)
                            .where(SourceRun.source_id.in_(sources), SourceRun.complete)
                            .order_by(SourceRun.observed_on)):
            runs[r.source_id].append(r)
        self.runs = runs
        self.latest = {sid: rows[-1] for sid, rows in runs.items()}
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
    q = (select(Variant.product_id, func.max(now.observed_on).label("observed_on"),
                func.min(now.price).label("price"), func.max(now.price).label("price_max"),
                func.count(now.id).label("variants"),
                func.sum(case((now.available, 1), else_=0)).label("available"),
                func.max(MARKDOWN).label("discount_pct"),
                func.min(now.feed_position).label("feed_position"),
                func.sum(case((then.id.is_not(None), now.price))).label("price_now"),
                func.sum(then.price).label("price_then"))
         .select_from(now).join(Variant, Variant.id == now.variant_id)
         .outerjoin(then, and_(then.variant_id == now.variant_id,
                               then.run_id.in_(run_ids(period.baseline)),
                               then.observed_on < now.observed_on))
         .group_by(Variant.product_id))
    if product_ids is None:
        return q.where(now.run_id.in_(run_ids(period.latest))).subquery()
    last = (select(Variant.product_id, func.max(VariantSnapshot.observed_on).label("observed_on"))
            .join(VariantSnapshot, VariantSnapshot.variant_id == Variant.id)
            .join(SourceRun, SourceRun.id == VariantSnapshot.run_id)
            .where(Variant.product_id.in_(product_ids), SourceRun.complete)
            .group_by(Variant.product_id).subquery())
    return q.join(last, and_(last.c.product_id == Variant.product_id,
                             last.c.observed_on == now.observed_on)).subquery()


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

    def cards(self, query=None) -> list[dict]:
        return [self._card(r) for r in self.db.execute(self.query if query is None else query)]

    def _card(self, r) -> dict:
        p, latest, baseline = r.ProductV2, self.period.latest.get(r.Source.id), self.period.baseline.get(r.Source.id)
        changed = r.price_then and baseline
        return {
            "id": p.id, "name": p.title, "brand": p.vendor or "", "source": r.Source.canonical_url,
            "currency": None if r.Source.currency == UNKNOWN_CURRENCY else r.Source.currency,
            "category": p.normalized_category or "Uncategorized", "subcategory": p.normalized_subcategory,
            "material": p.normalized_material, "color": p.normalized_color, "print": p.normalized_print,
            "image_url": p.image_url or "",
            "published_on": p.published_at and p.published_at.date(), "first_seen_on": p.first_seen_at.date(),
            "price": money(r.price), "price_max": money(r.price_max),
            "discount_pct": round(float(r.discount_pct or 0), 1),
            "change_pct": round((float(r.price_now) / float(r.price_then) - 1) * 100, 2) if changed else None,
            "change_since": baseline.observed_on if changed else None,
            "variants": r.variants or 0, "available": r.available or 0,
            "observed_on": r.observed_on,
            "listed": bool(latest and r.observed_on == latest.observed_on),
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
    cards = {c["id"]: c for c in Listing(db, sources, product_ids=ids).cards()}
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
    q = (select(now.observed_on.label("date"), func.min(now.price).label("price_min"),
                func.max(now.price).label("price_max"), func.max(MARKDOWN).label("discount_pct"),
                func.count(now.id).label("variants"),
                func.sum(case((now.available, 1), else_=0)).label("available"))
         .select_from(now).join(Variant, Variant.id == now.variant_id)
         .join(SourceRun, SourceRun.id == now.run_id)
         .where(Variant.product_id == product_id, SourceRun.complete)
         .group_by(now.observed_on).order_by(now.observed_on))
    if since:
        q = q.where(now.observed_on >= since)
    return [{**r, "price_min": money(r["price_min"]), "price_max": money(r["price_max"]),
             "discount_pct": round(float(r["discount_pct"] or 0), 1)} for r in db.execute(q).mappings()]
