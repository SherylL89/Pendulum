"""Read-only cross-store comparison. Keyset pages bound CPU, payload and memory."""
from pricing import fresh_since, eligible, market
from catalog import offer_details

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from auth import current_tenant
from db import get_db
from fashion_rules import GARMENTS, classify, compare
from models import ProductV2 as Product, Source, SourceRun, Variant, VariantSnapshot as Snapshot
from signals import _watched

router = APIRouter(prefix="/matches")
PAGE = 12
WINDOW = 600
MAX_ID = 2**31 - 1


def _current(tenant_id):
    # Use the unique source/date index and look up only that day's variants for
    # each qualifying product. Explicitly require the matching source's run.
    latest = (select(SourceRun.id).where(SourceRun.source_id == Product.source_id, SourceRun.complete)
              .order_by(SourceRun.observed_on.desc()).limit(1).correlate(Product).scalar_subquery())
    # Keep this lookup nested so SQLite cannot rescan an entire run per product.
    price = (select(Snapshot.price).where(Snapshot.variant_id == Variant.id,
                                         Snapshot.run_id == SourceRun.id,
                                         Snapshot.observed_on == SourceRun.observed_on, eligible(Snapshot))
             .correlate(Variant, SourceRun, Source))
    variants = select(Variant.id).where(Variant.product_id == Product.id).correlate(Product)
    return (select(Product.id, Product.source_id, Product.title, Product.vendor, Product.image_url,
                   Product.raw_category, Product.normalized_category, Product.normalized_subcategory,
                   Product.normalized_material, Product.normalized_color, Product.normalized_print,
                   Source.canonical_url, Source.currency, SourceRun.observed_on,
                   SourceRun.id.label("run_id"))
            .select_from(Product).join(Source, Product.source_id == Source.id)
            .join(SourceRun, SourceRun.id == latest)
            .where(Product.source_id.in_(_watched(tenant_id)), Source.status == "active", SourceRun.completed_at >= fresh_since(),
                   variants.where(price.exists()).exists()))


def _cards(db, rows):
    details = offer_details(db, [r.id for r in rows], {r.run_id for r in rows})
    return [{"id": r.id, "name": r.title, "brand": r.vendor, "source": r.canonical_url,
             "image_url": r.image_url or "", "currency": r.currency,
             "observed_on": r.observed_on, "market": market(r.canonical_url), **details[r.id]}
            for r in rows if r.id in details]


@router.get("/search")
def search(q: str = Query("", max_length=100), after: int = Query(0, ge=0, le=MAX_ID),
           tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    query = _current(tenant_id).where(Product.id > after)
    if term := q.strip():
        query = query.where(or_(*(col.icontains(term, autoescape=True) for col in
                                  (Product.title, Product.vendor, Source.canonical_url, Product.raw_category,
                                   Product.normalized_category, Product.normalized_subcategory))))
    rows = db.execute(query.order_by(Product.id).limit(PAGE + 1)).all()
    return {"items": _cards(db, rows[:PAGE]), "next": rows[PAGE - 1].id if len(rows) > PAGE else None}


def _delta(base, match):
    if (base["currency"] and base["currency"] == match["currency"] and base["price"] > 0
            and match["price"] > 0 and base["market"] and base["market"] == match["market"]):
        return round(float(100 * (match["price"] - base["price"]) / base["price"]), 1)
    return None


@router.get("/{product_id}")
def matches(product_id: int, after: int = Query(0, ge=0, le=MAX_ID),
            tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    current = _current(tenant_id)
    row = db.execute(current.where(Product.id == product_id)).first() if 0 < product_id <= MAX_ID else None
    result = {"product": None, "matches": [], "next": None, "checked": 0}
    anchors = _cards(db, [row]) if row else []
    if not anchors:
        return {**result, "reason": "This product is outside your active stores or has no eligible offer in a complete collection within 26 hours."}
    anchor = classify(row)
    result["product"] = base = {**anchors[0], "profile": anchor}
    if not anchor:
        return {**result, "reason": "We couldn’t identify a supported garment in this product’s text."}
    if not set(anchor["attributes"]) - {"Color", "Audience"}:
        return {**result, "reason": "Too little detail to compare styles. Look for a fabric, cut, print or other garment feature."}

    # A loose SQL filter admits false positives, which the stricter word rules
    # remove. The final word also covers punctuation variants such as T-shirt.
    words = {alias.split()[-1] for alias in GARMENTS[anchor["kind"]][2].split("|")}
    text = func.lower(Product.title + " " + func.coalesce(Product.raw_category, "") + " " +
                      func.coalesce(Product.normalized_subcategory, "") + " " +
                      func.coalesce(Product.normalized_category, ""))
    query = current.where(Product.source_id != row.source_id, Product.id > after,
                          or_(*(text.contains(w) for w in sorted(words))))
    candidates = db.execute(query.order_by(Product.id).limit(WINDOW + 1)).all()
    if len(candidates) > WINDOW:
        result["next"] = candidates[WINDOW - 1].id
    ranked = []
    for candidate in candidates[:WINDOW]:
        result["checked"] += 1
        profile = classify(candidate)
        if evidence := compare(anchor, profile):
            ranked.append((candidate, {**evidence, "profile": profile}))
    top = sorted(ranked, key=lambda pair: (-pair[1]["score"], pair[0].id))[:PAGE]
    by_id = {candidate.id: evidence for candidate, evidence in top}
    result["matches"] = [{**card, **by_id[card["id"]], "delta": _delta(base, card)}
                         for card in _cards(db, [candidate for candidate, _ in top])]
    if not ranked:
        result["reason"] = "No comparable style in this group. We need another watched store with the same garment and a shared feature."
    return result
