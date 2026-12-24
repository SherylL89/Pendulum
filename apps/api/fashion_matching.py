"""Rank eligible competitors globally. Search uses ID cursors, ranked pages use offsets."""
from pricing import fresh_since, eligible, market
from catalog import offer_details

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from auth import current_tenant
from db import get_db
from fashion_rules import GARMENTS, classify, compare, feature_tokens
from models import ProductV2 as Product, Source, SourceRun, Variant, VariantSnapshot as Snapshot
from signals import _watched

router = APIRouter(prefix="/matches")
PAGE = 12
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

    # Both SQL tests are necessary, never sufficient. Keep all aliases and
    # normalized fields, then enforce word boundaries and conflicts in Python.
    words = {alias.split()[-1] for alias in GARMENTS[anchor["kind"]][2].split("|")}
    text = func.lower(Product.title + " " + func.coalesce(Product.raw_category, "") + " " +
                      func.coalesce(Product.normalized_subcategory, "") + " " +
                      func.coalesce(Product.normalized_category, ""))
    attributes = (text + " " + func.lower(func.coalesce(Product.normalized_material, "") + " " +
                  func.coalesce(Product.normalized_color, "") + " " + func.coalesce(Product.normalized_print, "")))
    query = current.where(Product.source_id != row.source_id,
                          or_(*(text.contains(w) for w in sorted(words))),
                          or_(*(attributes.contains(w) for w in sorted(feature_tokens(anchor)))))
    ranked = []
    # Stream narrow candidates. Only fetch image, vendor and offer evidence
    # for the requested page. Profiles are keyed by all classifier inputs.
    fields = (Product.id, Product.title, Product.raw_category, Product.normalized_category,
              Product.normalized_subcategory, Product.normalized_material,
              Product.normalized_color, Product.normalized_print)
    for candidate in db.execute(query.with_only_columns(*fields).execution_options(yield_per=512)):
        result["checked"] += 1
        profile = classify(candidate)
        if evidence := compare(anchor, profile):
            ranked.append((evidence["strength"] != "Strong", -evidence["score"],
                           candidate.id, evidence, profile))
    ranked.sort(key=lambda item: item[:3])
    result["total"] = len(ranked)
    page = ranked[after:after + PAGE]
    if after + PAGE < len(ranked):
        result["next"] = after + PAGE
    if page:
        records = db.execute(current.where(Product.id.in_([r[2] for r in page]))).all()
        cards = {card["id"]: card for card in _cards(db, records)}
        for _, _, pid, evidence, profile in page:
            if card := cards.get(pid):
                result["matches"].append({**card, **evidence, "profile": profile,
                                          "delta": _delta(base, card)})
    if not ranked:
        result["reason"] = "No suitable match. Other eligible stores need a shared garment and feature without conflicting cuts or fits."
    elif not page:
        result["reason"] = "No more results. Return to the first page to see the current ranking."
    return result
