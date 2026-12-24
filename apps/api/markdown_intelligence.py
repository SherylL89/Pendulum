"""Markdown Intelligence: advertised discount analysis and observed price-drop detection.

NOTE ON ADVERTISED DISCOUNTS
  compare_at_price > price in the store feed. The store sets this; promo conditions
  (duration, eligibility, regional scope, minimum purchase) are not in the feed and
  therefore unknown.

NOTE ON ACTUAL PRICE DROPS
  Observed when the average price of matched variants is lower in the latest complete collection run vs the
  baseline run for that source. This is a factual price observation — permanent repricing,
  corrections and exchange-rate adjustments look identical to a promotion.

NOTE ON COVERAGE
  Only sources with at least one complete collection run appear. Comparison data
  (actual drops) requires two complete runs within the lookback window.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

import auth
from catalog import Listing
from pricing import CURRENCIES, eligible, market, percentage
from db import get_db
from models import ProductV2, Source, SourceRun, Variant, VariantSnapshot
from signals import CATEGORY, UNKNOWN_CURRENCY, _tracking, _watched

router = APIRouter(prefix="/markdowns")

LOOKBACK_DEFAULT = 30


# ───────────────────────── helpers ─────────────────────────

def _quantiles(values: list[float]) -> dict | None:
    """Five-number summary: min, q1, median, q3, max."""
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

    return {
        "min": round(s[0], 2),
        "q1": round(q(0.25), 2),
        "median": round(q(0.5), 2),
        "q3": round(q(0.75), 2),
        "max": round(s[-1], 2),
    }


def _currency(raw: str | None) -> str | None:
    return raw if raw in CURRENCIES else None


def _tier_case(col):
    """Only positive advertised discounts enter the chart."""
    c = col
    return case(
        (c.is_(None), "Unknown"),
        (c <= 0, "No discount"),
        (c <= 20, "Up to 20%"),
        (c <= 40, "20–40%"),
        (c <= 60, "40–60%"),
        else_="Over 60%",
    )


# ───────────────────────── per-product base subquery ─────────────────────────

def _build_base(listing: Listing, category: str | None, source_id: int | None):
    """One row per product with pricing facts, source, and category columns."""
    fc = listing.facts.c
    q = (
        select(
            ProductV2.id.label("product_id"),
            func.coalesce(ProductV2.normalized_category, "Uncategorized").label("category"),
            ProductV2.vendor.label("vendor"),
            ProductV2.source_id.label("source_id"),
            Source.canonical_url.label("source_url"),
            case(
                (Source.currency == UNKNOWN_CURRENCY, None), else_=Source.currency
            ).label("currency"),
            fc.discount_pct,
            fc.raw_advertised,
            fc.price,
            fc.price_now,
            fc.price_then,
        )
        .select_from(listing.facts)
        .join(ProductV2, ProductV2.id == fc.product_id)
        .join(Source, Source.id == ProductV2.source_id)
    )
    if category:
        q = q.where(func.coalesce(ProductV2.normalized_category, "Uncategorized") == category)
    if source_id is not None:
        q = q.where(ProductV2.source_id == source_id)
    return q.subquery("mdi_base")


# ───────────────────────── aggregate builder ─────────────────────────

_ADV_NOTE = "Largest advertised discount on an available, positively priced variant against the store’s comparison price. Promo conditions are unknown."

_DROP_NOTE_HAS = (
    "Average price fell across eligible variants in both the first and latest complete runs in the selected window. "
    "Does not distinguish promotions from permanent price changes."
)

_DROP_NOTE_NONE = (
    "No comparison available: requires matching variants in two complete runs within the window."
)


def _aggregate(db: Session, listing: Listing, category: str | None, source_id: int | None) -> dict:
    if not listing.period.latest:
        return _empty()

    base = _build_base(listing, category, source_id)
    all_count, raw_advertised = db.execute(select(
        func.count(), func.coalesce(func.sum(base.c.raw_advertised), 0)).select_from(base)).one()
    base = select(base).where(base.c.price.is_not(None)).subquery()
    bc = base.c

    _has_drop = and_(bc.price_then > 0, bc.price_now < bc.price_then)
    _is_comparable = bc.price_then > 0

    # --- Overall aggregate (single SQL query) ---
    agg = db.execute(select(
        func.count().label("total"),
        func.count(bc.discount_pct).label("covered"),
        func.coalesce(func.sum(case((bc.discount_pct > 0, 1), else_=0)), 0).label("adv_count"),
        func.avg(case((bc.discount_pct > 0, bc.discount_pct))).label("avg_adv"),
        func.coalesce(func.sum(case((_is_comparable, 1), else_=0)), 0).label("comparable"),
        func.coalesce(func.sum(case((_has_drop, 1), else_=0)), 0).label("drop_count"),
        func.avg(case((_has_drop, (1.0 - bc.price_now / bc.price_then) * 100.0))).label("avg_drop_pct"),
    ).select_from(base)).one()

    total = int(agg.total or 0)
    adv_count = int(agg.adv_count or 0)
    comparable = int(agg.comparable or 0)
    drop_count = int(agg.drop_count or 0)

    # --- Discount tiers (SQL) ---
    tier_rows = db.execute(
        select(_tier_case(bc.discount_pct).label("tier"), func.count().label("n"))
        .select_from(base)
        .group_by("tier")
    ).all()
    tier_map = {r.tier: r.n for r in tier_rows}
    tier_order = ["Up to 20%", "20–40%", "40–60%", "Over 60%"]
    adv_tiers = [
        {
            "tier": t,
            "count": tier_map.get(t, 0),
            "pct": round(tier_map.get(t, 0) / total * 100, 1) if total else 0,
        }
        for t in tier_order
    ]

    # --- By currency: quantiles need Python, so fetch (currency, price, discount_pct) rows ---
    cur_rows = db.execute(select(bc.source_url, bc.currency, bc.price, bc.discount_pct).select_from(base)).all()
    by_cur: dict[tuple, dict] = {}
    for r in cur_rows:
        cur = r.currency or "Unknown"
        entry = by_cur.setdefault((cur, market(r.source_url) or r.source_url), {"prices": [], "disc_pcts": []})
        if r.price is not None:
            entry["prices"].append(float(r.price))
        if r.discount_pct and r.discount_pct > 0:
            entry["disc_pcts"].append(float(r.discount_pct))

    by_currency = []
    for (cur, scope), e in sorted(by_cur.items(), key=lambda x: -len(x[1]["prices"])):
        cnt = len(e["prices"])
        disc = len(e["disc_pcts"])
        q_data = _quantiles(e["prices"])
        by_currency.append({
            "currency": cur, "scope": scope,
            "total": cnt,
            "discounted": disc,
            "discounted_pct": round(disc / cnt * 100, 1) if cnt else 0,
            "avg_discount_pct": percentage(sum(e["disc_pcts"]) / disc) if disc else None,
            **(q_data or {}),
        })

    # --- By category (SQL) ---
    cat_rows = db.execute(select(
        bc.category,
        func.count().label("total"),
        func.count(bc.discount_pct).label("covered"),
        func.coalesce(func.sum(case((bc.discount_pct > 0, 1), else_=0)), 0).label("adv_count"),
        func.avg(case((bc.discount_pct > 0, bc.discount_pct))).label("avg_adv"),
        func.coalesce(func.sum(case((_is_comparable, 1), else_=0)), 0).label("comparable"),
        func.coalesce(func.sum(case((_has_drop, 1), else_=0)), 0).label("drop_count"),
    ).select_from(base).group_by(bc.category).order_by(func.count().desc())).all()

    by_category = [
        {
            "category": r.category,
            "total": r.total, "missing_compare": r.total - r.covered,
            "discounted": r.adv_count,
            "discounted_pct": round(r.adv_count / r.total * 100, 1) if r.total else 0,
            "avg_discount_pct": percentage(r.avg_adv) if r.avg_adv else None,
            "comparable": r.comparable,
            "price_drops": r.drop_count,
            "price_drop_pct": round(r.drop_count / r.comparable * 100, 1) if r.comparable else None,
        }
        for r in cat_rows
    ]

    # --- By store (SQL) ---
    store_rows = db.execute(select(
        bc.source_id,
        bc.source_url,
        bc.currency,
        func.count().label("total"),
        func.count(bc.discount_pct).label("covered"),
        func.coalesce(func.sum(case((bc.discount_pct > 0, 1), else_=0)), 0).label("adv_count"),
        func.avg(case((bc.discount_pct > 0, bc.discount_pct))).label("avg_adv"),
        func.coalesce(func.sum(case((_is_comparable, 1), else_=0)), 0).label("comparable"),
        func.coalesce(func.sum(case((_has_drop, 1), else_=0)), 0).label("drop_count"),
    ).select_from(base)
     .group_by(bc.source_id, bc.source_url, bc.currency)
     .order_by(func.count().desc())).all()

    period_runs = listing.period.runs
    by_store = [
        {
            "source_id": r.source_id,
            "url": r.source_url,
            "currency": r.currency,
            "total": r.total, "missing_compare": r.total - r.covered,
            "discounted": r.adv_count,
            "discounted_pct": round(r.adv_count / r.total * 100, 1) if r.total else 0,
            "avg_discount_pct": percentage(r.avg_adv) if r.avg_adv else None,
            "comparable": r.comparable,
            "price_drops": r.drop_count,
            "price_drop_pct": round(r.drop_count / r.comparable * 100, 1) if r.comparable else None,
            "complete_runs": len(period_runs.get(r.source_id, [])),
        }
        for r in store_rows
    ]

    return {
        "total": total, "all_listings": all_count, "missing_compare": total - agg.covered,
        "raw_advertised": raw_advertised,
        "advertised": {
            "count": adv_count,
            "penetration_pct": round(adv_count / total * 100, 1) if total else 0,
            "avg_discount_pct": percentage(agg.avg_adv) if agg.avg_adv else None,
            "by_tier": adv_tiers,
            "note": _ADV_NOTE,
        },
        "price_drops": {
            "comparable": comparable,
            "count": drop_count,
            "penetration_pct": round(drop_count / comparable * 100, 1) if comparable else 0,
            "avg_drop_pct": round(float(agg.avg_drop_pct), 1) if agg.avg_drop_pct else None,
            "note": _DROP_NOTE_HAS if comparable else _DROP_NOTE_NONE,
        },
        "by_currency": by_currency,
        "by_category": by_category,
        "by_store": by_store,
    }


def _empty() -> dict:
    return {
        "total": 0, "all_listings": 0, "missing_compare": 0, "raw_advertised": 0,
        "advertised": {
            "count": 0,
            "penetration_pct": 0,
            "avg_discount_pct": None,
            "by_tier": [],
            "note": _ADV_NOTE,
        },
        "price_drops": {
            "comparable": 0,
            "count": 0,
            "penetration_pct": 0,
            "avg_drop_pct": None,
            "note": _DROP_NOTE_NONE,
        },
        "by_currency": [],
        "by_category": [],
        "by_store": [],
    }


# ───────────────────────── day-one sale penetration ─────────────────────────

def _day_one_sale(
    db: Session,
    watched,
    days: int,
    category: str | None,
    source_id: int | None,
) -> dict:
    """Of products first observed in a complete run within the lookback, what fraction
    already carried a compare_at_price discount on that first observation?"""
    latest_on = db.scalar(
        select(func.max(SourceRun.observed_on))
        .where(SourceRun.source_id.in_(watched), SourceRun.complete)
    )
    _note = (
        "Eligible products discounted when first observed. The first import establishes a baseline. Launch dates are unverified. "
        "Only covers products first collected within this lookback window."
    )
    if not latest_on:
        return {"new_products": 0, "with_discount": 0, "penetration_pct": 0, "note": _note}

    since_date = latest_on - timedelta(days=days)

    # Earliest complete snapshot date per product (with optional filters)
    first_snap_q = (
        select(Variant.product_id, func.min(VariantSnapshot.observed_on).label("first_on"))
        .select_from(VariantSnapshot)
        .join(Variant, Variant.id == VariantSnapshot.variant_id)
        .join(ProductV2, ProductV2.id == Variant.product_id)
        .join(SourceRun, SourceRun.id == VariantSnapshot.run_id)
        .where(SourceRun.source_id.in_(watched), SourceRun.complete)
    )
    if category:
        first_snap_q = first_snap_q.where(
            func.coalesce(ProductV2.normalized_category, "Uncategorized") == category
        )
    if source_id is not None:
        first_snap_q = first_snap_q.where(ProductV2.source_id == source_id)
    first_snap = first_snap_q.group_by(Variant.product_id).subquery("fs")

    # Only products whose earliest complete snapshot falls within the lookback window
    new_pids = (
        select(first_snap.c.product_id, first_snap.c.first_on)
        .where(first_snap.c.first_on >= since_date)
    ).subquery("np")

    # Did each new product have a compare_at discount on its first snapshot?
    had_disc = (
        select(
            Variant.product_id,
            func.max(case(
                (and_(
                    VariantSnapshot.compare_at_price.is_not(None),
                    VariantSnapshot.compare_at_price > VariantSnapshot.price,
                ), 1),
                else_=0,
            )).label("had_discount"),
        )
        .select_from(VariantSnapshot)
        .join(Variant, Variant.id == VariantSnapshot.variant_id)
        .join(SourceRun, SourceRun.id == VariantSnapshot.run_id)
        .join(new_pids, and_(
            new_pids.c.product_id == Variant.product_id,
            new_pids.c.first_on == VariantSnapshot.observed_on,
        ))
        .join(Source, Source.id == SourceRun.source_id)
        .where(SourceRun.complete, eligible(VariantSnapshot))
        .group_by(Variant.product_id)
    ).subquery("hd")

    row = db.execute(select(
        func.count().label("new_products"),
        func.coalesce(func.sum(had_disc.c.had_discount), 0).label("with_discount"),
    ).select_from(had_disc)).one()

    new_total = int(row.new_products or 0)
    with_disc = int(row.with_discount or 0)
    return {
        "new_products": new_total,
        "with_discount": with_disc,
        "penetration_pct": round(with_disc / new_total * 100, 1) if new_total else 0,
        "note": _note,
    }


# ───────────────────────── routes ─────────────────────────

@router.get("")
def markdowns_summary(
    days: int = Query(LOOKBACK_DEFAULT, ge=1, le=365),
    category: str | None = None,
    source_id: int | None = None,
    tenant_id: int = Depends(auth.current_tenant),
    db: Session = Depends(get_db),
):
    """Markdown intelligence summary: advertised discounts, actual price drops, and day-one
    sale penetration across the tenant's active watchlists.

    advertised: compare_at_price > price in the feed. Promo conditions unknown.
    price_drops: average price lower across matched variants. Not necessarily a promo.
    day_one_sale: products that already had a compare_at discount on first collection.
    """
    watched = _watched(tenant_id)
    tracking = _tracking(db, watched)
    listing = Listing(db, watched, days)

    agg = _aggregate(db, listing, category, source_id)
    day_one = _day_one_sale(db, watched, days, category, source_id)

    # Watched source options for client-side filters
    source_opts = db.execute(
        select(Source.id, Source.canonical_url, Source.currency)
        .join(ProductV2, ProductV2.source_id == Source.id)
        .where(ProductV2.source_id.in_(watched))
        .distinct()
        .order_by(Source.canonical_url)
    ).all()

    return {
        "tracking": {
            **tracking, **listing.period.coverage,
            "as_of": listing.period.observed_on,
            "since": listing.period.since,
        },
        "lookback_days": days,
        **agg,
        "day_one_sale": day_one,
        "filters": {
            "categories": [r["category"] for r in agg["by_category"]],
            "sources": [
                {"id": r.id, "url": r.canonical_url, "currency": _currency(r.currency)}
                for r in source_opts
            ],
        },
    }


@router.get("/products")
def markdowns_products(
    days: int = Query(LOOKBACK_DEFAULT, ge=1, le=365),
    category: str | None = None,
    source_id: int | None = None,
    all_listings: bool = False,
    missing_compare: bool = False,
    only_advertised: bool = False,
    only_drops: bool = False,
    sort: Literal["discount", "drop", "demand"] = "discount",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    tenant_id: int = Depends(auth.current_tenant),
    db: Session = Depends(get_db),
):
    """Products from active watched stores, with both advertised and actual-drop details.

    items use the standard ProductT shape; change_pct < 0 indicates an actual price drop,
    discount_pct > 0 indicates an advertised compare_at markdown.
    """
    watched = _watched(tenant_id)
    listing = Listing(db, watched, days)
    facts = listing.facts.c
    q = listing.query
    if not all_listings or missing_compare:
        q = q.where(facts.price.is_not(None))
    if missing_compare:
        q = q.where(facts.discount_pct.is_(None))

    if category:
        q = q.where(CATEGORY == category)
    if source_id is not None:
        q = q.where(ProductV2.source_id == source_id)
    if only_advertised:
        q = q.where(facts.discount_pct > 0)
    if only_drops:
        q = q.where(and_(facts.price_then.is_not(None), facts.price_now < facts.price_then))

    total = db.scalar(
        select(func.count()).select_from(q.with_only_columns(ProductV2.id).subquery())
    )

    if sort == "discount":
        order: tuple = (facts.discount_pct.desc().nullslast(), ProductV2.id)
    elif sort == "drop":
        # Smallest price_now/price_then ratio = largest drop; non-comparable products last
        ratio = case(
            (and_(facts.price_then.is_not(None), facts.price_then > 0),
             facts.price_now / facts.price_then),
            else_=1.0,
        )
        order = (ratio, ProductV2.id)
    else:
        order = listing.by_demand

    cards = listing.cards(q.order_by(*order).limit(limit).offset(offset))

    return {
        "tracking": _tracking(db, watched),
        "total": total,
        "items": cards,
    }
