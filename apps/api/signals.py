"""Demand signals for the sources on the tenant's watchlists, each with its evidence.

Wording matters: these are observed availability changes and demand inferred from them."""

from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

import auth
from db import get_db
from derived import demand_signals, transitions
from models import ProductV2, Source, SourceRun, Variant, Watchlist, WatchlistSource

router = APIRouter(prefix="/signals")

signal = demand_signals.c
CATEGORY = func.coalesce(ProductV2.normalized_category, "Uncategorized")
UNKNOWN_CURRENCY = "XXX"         # as stored by the collector


def _rank(confidence):
    return case({"high": 0, "medium": 1, "low": 2}, value=confidence)


def _watched(tenant_id: int):
    """Source IDs on the tenant's active watchlists. RLS is only the backstop."""
    return (select(WatchlistSource.source_id).join(Watchlist, Watchlist.id == WatchlistSource.watchlist_id)
            .where(Watchlist.tenant_id == tenant_id, Watchlist.active))


def _tracking(db: Session, watched) -> dict:
    """How much history there is, so an empty list can be explained."""
    runs = (select(func.count(SourceRun.id)).where(SourceRun.source_id.in_(watched), SourceRun.complete)
            .group_by(SourceRun.source_id).subquery())
    return {
        "sources": db.scalar(select(func.count()).select_from(watched.distinct().subquery())),
        "complete_days": db.scalar(select(func.max(runs.c[0]))) or 0,  # of the longest-tracked source
    }


def _product(p: ProductV2, s: Source) -> dict:
    return {
        "product_id": p.id, "name": p.title, "brand": p.vendor or "",
        "category": p.normalized_category or "Uncategorized", "image_url": p.image_url or "",
        "source": s.canonical_url, "currency": None if s.currency == UNKNOWN_CURRENCY else s.currency,
    }


def _transitions(db: Session, product_ids) -> dict[int, list[dict]]:
    """Every observed change per product, oldest first."""
    out = defaultdict(list)
    rows = db.execute(
        select(transitions, Variant.size, Variant.color).join(Variant, Variant.id == transitions.c.variant_id)
        .where(transitions.c.product_id.in_(product_ids))
        .order_by(transitions.c.observed_on, transitions.c.variant_id, transitions.c.event_type))
    for r in rows.mappings():
        out[r["product_id"]].append({
            "variant_id": r["variant_id"], "size": r["size"], "color": r["color"], "event": r["event_type"],
            "previous_on": r["previous_on"], "observed_on": r["observed_on"],
            "uncertainty_days": r["uncertainty_days"], "confirmed_on": r["confirmed_on"],
            "sold_out_on": r["sold_out_on"], "price": float(r["price"]),
            "compare_at_price": None if r["compare_at_price"] is None else float(r["compare_at_price"]),
            "marked_down": bool(r["marked_down"]),
        })
    return out


def _evidence(sig, changes: list[dict]) -> list[dict]:
    """The changes behind one signal: those in its window, plus the sellouts that restocks ended."""
    event = "sellout" if sig.signal_type == "sellout" else "restock"
    found = [c for c in changes if c["event"] == event and sig.window_start <= c["observed_on"] <= sig.observed_on]
    ended = {(c["variant_id"], c["sold_out_on"]) for c in found if c["sold_out_on"]}
    return [c for c in changes if c in found
            or (c["event"] == "sellout" and (c["variant_id"], c["observed_on"]) in ended)]


def _dates(events: list[dict]) -> str:
    first, last = events[0]["observed_on"], events[-1]["observed_on"]
    return f"on {first}" if first == last else f"between {first} and {last}"


def _labels(events: list[dict]) -> str:
    """'3 sizes (S, M, L)', or the variants themselves when the feed has no sizes."""
    sizes = list(dict.fromkeys(e["size"] for e in events if e["size"]))
    if sizes:
        return f"{len(sizes)} size{'s' * (len(sizes) > 1)} ({', '.join(sizes)})"
    n = len({e["variant_id"] for e in events})
    return f"{n} variant{'s' * (n > 1)} without a listed size"


def _summary(sig, evidence: list[dict]) -> str:
    sellouts = [e for e in evidence if e["event"] == "sellout"]
    restocks = [e for e in evidence if e["event"] == "restock"]
    parts = []
    if sellouts:
        parts.append(f"{_labels(sellouts)} observed sold out {_dates(sellouts)}")
    if restocks:
        parts.append(f"{_labels(restocks)} observed back in stock {_dates(restocks)}")
    return "; ".join(parts) + ("; markdown observed" if sig.marked_down else "; no markdown observed")


def _signal(sig, changes: list[dict]) -> dict:
    evidence = _evidence(sig, changes)
    return {
        "signal_type": sig.signal_type, "confidence": sig.confidence, "observed_on": sig.observed_on,
        "marked_down": bool(sig.marked_down), "summary": _summary(sig, evidence), "evidence": evidence,
    }


@router.get("")
def list_signals(
    confidence: Literal["high", "medium", "low"] | None = None,
    signal_type: Literal["demand", "sellout", "restock"] | None = None,
    brand: str | None = None,
    category: str | None = None,
    sort: Literal["date", "confidence"] = "date",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    tenant_id: int = Depends(auth.current_tenant),
    db: Session = Depends(get_db),
):
    """The latest matching signal of each type per product; /signals/{id} has the earlier ones."""
    watched = _watched(tenant_id)
    matching = (select(demand_signals, func.row_number().over(
                    partition_by=(signal.product_id, signal.signal_type),
                    order_by=signal.observed_on.desc()).label("recency"))
                .join(ProductV2, ProductV2.id == signal.product_id)
                .where(signal.source_id.in_(watched)))
    for expression, value in ((signal.confidence, confidence), (signal.signal_type, signal_type),
                              (ProductV2.vendor, brand), (CATEGORY, category)):
        if value:
            matching = matching.where(expression == value)
    matching = matching.subquery()
    latest = matching.c.recency == 1

    rank, by_date = _rank(matching.c.confidence), matching.c.observed_on.desc()
    order = (rank, by_date) if sort == "confidence" else (by_date, rank)
    rows = db.execute(
        select(matching, ProductV2, Source)
        .join(ProductV2, ProductV2.id == matching.c.product_id).join(Source, Source.id == matching.c.source_id)
        .where(latest).order_by(*order, matching.c.product_id, matching.c.signal_type)
        .limit(limit).offset(offset)).all()
    changes = _transitions(db, {r.product_id for r in rows})

    def options(expression):
        return list(db.scalars(select(expression).distinct().select_from(demand_signals)
                               .join(ProductV2, ProductV2.id == signal.product_id)
                               .where(signal.source_id.in_(watched), expression.is_not(None))
                               .order_by(expression)))

    return {
        "tracking": _tracking(db, watched),
        "total": db.scalar(select(func.count()).select_from(matching).where(latest)),
        "brands": options(ProductV2.vendor),
        "categories": options(CATEGORY),
        "items": [{**_product(r.ProductV2, r.Source), **_signal(r, changes[r.product_id])} for r in rows],
    }


@router.get("/{product_id}")
def signal_history(product_id: int, tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db)):
    """Every signal of one product, newest first, and every change behind them, delistings included."""
    row = db.execute(
        select(ProductV2, Source).join(Source, Source.id == ProductV2.source_id)
        .where(ProductV2.id == product_id, ProductV2.source_id.in_(_watched(tenant_id)))).first()
    if row is None:  # the same answer whether it does not exist or is not watched
        raise HTTPException(404)
    changes = _transitions(db, [product_id])[product_id]
    history = db.execute(select(demand_signals).where(signal.product_id == product_id)
                         .order_by(signal.observed_on.desc(), _rank(signal.confidence))).all()
    return {**_product(row.ProductV2, row.Source),
            "signals": [_signal(s, changes) for s in history],
            "changes": changes[::-1]}
