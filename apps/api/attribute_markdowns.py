"""Attribute-level markdown intelligence.

Breaks down advertised discount penetration, mean advertised discount on discounted offers,
and median eligible price by fashion attribute across the tenant's active watchlists.

Each row reports deterministic evidence:
  count              eligible products carrying this attribute value
  advertised         products with an eligible advertised discount
  advertised_pct     advertised / count
  avg_discount_pct   mean advertised discount on discounted products only
  median_eligible_price  median eligible price; null when multiple currencies are present
  currency           single currency when unambiguous; null otherwise
  missing_compare    eligible products in this group with no compare_at_price
  small_sample       true when count < SMALL_SAMPLE

Denominators are always explicit:
  total_eligible     all eligible products from the latest complete run per store
  classified         products recognized by fashion_rules (profile is not None)
  attribute_covered  classified products carrying the requested attribute dimension
  attribute_missing  classified products where the dimension was absent
  unclassified       not recognized (accessories, non-garments, unsupported types)

No AI calls, no paid models. No cross-currency price mixing.
Reuses the shared offer policy from pricing.py for advertised discount share,
mean advertised discount and median eligible price.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import auth
from catalog import Listing, by_ids
from db import get_db
from fashion_rules import classify, GARMENTS, RULES
from pricing import CURRENCIES, market, percentage
from models import ProductV2, Source
from signals import _tracking, _watched

router = APIRouter(prefix="/attribute-markdowns")

SMALL_SAMPLE = 5
LOOKBACK_DEFAULT = 30

# Maps the public `attribute` parameter to fashion_rules profile keys.
# None means the value is taken from profile["kind"] (the garment type itself).
ATTRIBUTE_KEYS: dict[str, str | None] = {
    "Kind": None,
    "Length": "Length",
    "Fit": "Fit",
    "Material": "Material",
    "Color": "Color",
    "Neck": "Neck",
    "Sleeve": "Sleeve",
    "Pattern": "Pattern",
    "Detail": "Detail",
    "Style": "Style",
}

VALID_KINDS = list(GARMENTS)


# ─────────────────────────── helpers ────────────────────────────────────────


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return round((s[mid - 1] + s[mid]) / 2 if n % 2 == 0 else s[mid], 2)


def _product_rows(
    db: Session,
    listing: Listing,
    category: str | None,
    source_id: int | None,
):
    """One lightweight DB row per eligible product: classify fields + pricing."""
    facts = listing.facts
    q = (
        select(
            ProductV2.id,
            ProductV2.title,
            ProductV2.raw_category,
            ProductV2.normalized_subcategory,
            ProductV2.normalized_category,
            ProductV2.normalized_material,
            ProductV2.normalized_print,
            ProductV2.normalized_color,
            Source.currency, Source.canonical_url,
            facts.c.price,
            facts.c.discount_pct,
            facts.c.price_now,
            facts.c.price_then,
            facts.c.feed_position,
        )
        .select_from(facts)
        .join(ProductV2, ProductV2.id == facts.c.product_id)
        .join(Source, Source.id == ProductV2.source_id)
        .where(facts.c.price.is_not(None))  # eligible only: price NULL = stale or invalid
    )
    if category:
        q = q.where(func.coalesce(ProductV2.normalized_category, "Uncategorized") == category)
    if source_id is not None:
        q = q.where(ProductV2.source_id == source_id)
    return db.execute(q).all()


def _classify_and_group(
    rows,
    attribute: str,
    kind_filter: str | None,
) -> tuple[int, int, int, dict]:
    """Run classify() on each row and group by attribute value.

    Returns (classified, attribute_covered, attribute_missing, groups).
    groups maps value -> {count, advertised, missing_compare, discounts, prices_by_cur}.
    """
    classified = 0
    attribute_covered = 0
    rule_key = ATTRIBUTE_KEYS.get(attribute)
    groups: dict[str, dict] = {}

    for row in rows:
        profile = classify(row)
        if profile is None:
            continue
        classified += 1

        if kind_filter and profile["kind"] != kind_filter:
            continue

        # Extract the requested attribute value.
        if rule_key is None:
            value = profile["kind"]
        else:
            attr_data = profile["attributes"].get(rule_key)
            if attr_data is None:
                continue
            value = attr_data["value"]

        attribute_covered += 1

        # Normalize currency; ignore unknown codes to prevent cross-currency mixing.
        currency = row.currency if row.currency in CURRENCIES else None

        g = groups.setdefault(value, {
            "count": 0,
            "advertised": 0,
            "missing_compare": 0,
            "discounts": [],
            "prices_by_cur": {}, "stores": set(),
        })
        g["count"] += 1
        g["stores"].add(row.canonical_url)

        # discount_pct semantics from pricing.py:
        #   None  → no compare_at_price in the feed (missing comparison)
        #   0     → compare_at_price ≤ price (not discounted)
        #   > 0   → advertised discount
        if row.discount_pct is None:
            g["missing_compare"] += 1
        else:
            disc = float(row.discount_pct)
            if disc > 0:
                g["advertised"] += 1
                g["discounts"].append(disc)

        if row.price is not None and currency:
            g["prices_by_cur"].setdefault(currency, []).append(float(row.price))

    attribute_missing = classified - attribute_covered
    return classified, attribute_covered, attribute_missing, groups


def _build_rows(groups: dict) -> list[dict]:
    rows_out = []
    for value, g in sorted(groups.items(), key=lambda x: -x[1]["count"]):
        count = g["count"]
        adv = g["advertised"]
        discs = g["discounts"]
        prices_by_cur = g["prices_by_cur"]

        # Median price: only unambiguous for a single currency within this group.
        # Do not mix USD and GBP prices.
        currencies_present = sorted(prices_by_cur)
        median_price = None
        price_currency = None
        markets = {market(url) for url in g["stores"]}
        comparable = len(g["stores"]) == 1 or (len(markets) == 1 and None not in markets)
        if len(currencies_present) == 1 and comparable:
            cur = currencies_present[0]
            median_price = _median(prices_by_cur[cur])
            price_currency = cur

        rows_out.append({
            "value": value,
            "count": count,
            "advertised": adv,
            "advertised_pct": round(adv / count * 100, 1) if count else 0,
            "avg_discount_pct": percentage(sum(discs) / len(discs)) if discs else None,
            "median_eligible_price": median_price,
            "currency": price_currency,
            "currencies": currencies_present,
            "missing_compare": g["missing_compare"],
            "small_sample": count < SMALL_SAMPLE,
        })
    return rows_out


# ─────────────────────────── routes ─────────────────────────────────────────


@router.get("")
def attribute_markdowns_summary(
    attribute: str = Query("Kind"),
    days: int = Query(LOOKBACK_DEFAULT, ge=1, le=365),
    category: str | None = None,
    source_id: int | None = None,
    kind_filter: str | None = None,
    tenant_id: int = Depends(auth.current_tenant),
    db: Session = Depends(get_db),
):
    """Attribute-level markdown breakdown.

    attribute: Kind | Length | Fit | Material | Color | Neck | Sleeve | Pattern | Detail | Style
    kind_filter: optional garment-type filter (e.g. Dress, Skirt); ignored when attribute=Kind

    Reuses the shared offer policy from pricing.py:
    - advertised discount share: compare_at_price > price on an eligible variant
    - mean advertised discount: over discounted products only
    - median eligible price: within a single currency group; null for mixed

    Explicit denominators are always returned. Attribute coverage, missing
    comparisons, and small samples are flagged but not excluded.
    """
    if attribute not in ATTRIBUTE_KEYS:
        attribute = "Kind"
    if kind_filter and kind_filter not in GARMENTS:
        kind_filter = None

    watched = _watched(tenant_id)
    tracking = _tracking(db, watched)
    listing = Listing(db, watched, days)

    rows = _product_rows(db, listing, category, source_id)
    total_eligible = len(rows)

    classified, attribute_covered, attribute_missing, groups = _classify_and_group(
        rows, attribute, kind_filter
    )
    result_rows = _build_rows(groups)

    unclassified = total_eligible - classified
    coverage_pct = round(classified / total_eligible * 100, 1) if total_eligible else 0
    attribute_coverage_pct = round(attribute_covered / classified * 100, 1) if classified else 0

    note = (
        f"fashion_rules classified {classified} of {total_eligible} eligible products ({coverage_pct}%). "
        f"Of those, {attribute_covered} carry a {attribute} attribute "
        f"({attribute_missing} classified without {attribute}). "
        f"{unclassified} not recognised (accessories, non-garments, unsupported types). "
        "Cross-store medians require one currency and a shared verified market."
    )

    return {
        "tracking": tracking,
        "attribute": attribute,
        "lookback_days": days,
        "total_eligible": total_eligible,
        "classified": classified,
        "coverage_pct": coverage_pct,
        "attribute_covered": attribute_covered,
        "attribute_coverage_pct": attribute_coverage_pct,
        "attribute_missing": attribute_missing,
        "unclassified": unclassified,
        "note": note,
        "rows": result_rows,
    }


@router.get("/products")
def attribute_markdowns_products(
    attribute: str = Query("Kind"),
    value: str = Query(...),
    days: int = Query(LOOKBACK_DEFAULT, ge=1, le=365),
    category: str | None = None,
    source_id: int | None = None,
    kind_filter: str | None = None,
    sort: Literal["discount", "drop", "demand"] = "discount",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    tenant_id: int = Depends(auth.current_tenant),
    db: Session = Depends(get_db),
):
    """Products carrying the given attribute value. Returns the standard ProductT shape.

    Classify and filter runs in Python after a single lightweight SQL query.
    For 20k products, classify() uses an lru_cache so each call is O(1) after
    the first request warms the cache.

    sort: discount | drop | demand
      - discount: largest advertised discount first
      - drop: largest observed price drop first
      - demand: feed position (approximate; signal join not available here)
    """
    if attribute not in ATTRIBUTE_KEYS:
        attribute = "Kind"
    if kind_filter and kind_filter not in GARMENTS:
        kind_filter = None

    watched = _watched(tenant_id)
    listing = Listing(db, watched, days)

    rows = _product_rows(db, listing, category, source_id)

    # Classify and filter to only products with the requested attribute value.
    rule_key = ATTRIBUTE_KEYS.get(attribute)
    matched: list = []
    for row in rows:
        profile = classify(row)
        if profile is None:
            continue
        if kind_filter and profile["kind"] != kind_filter:
            continue

        if rule_key is None:
            match_val = profile["kind"] == value
        else:
            attr_data = profile["attributes"].get(rule_key)
            match_val = attr_data is not None and attr_data["value"] == value

        if match_val:
            matched.append(row)

    # Sort in Python since SQL sort depends on the full listing join.
    if sort == "discount":
        matched.sort(
            key=lambda r: (-(float(r.discount_pct) if r.discount_pct else 0.0), r.id)
        )
    elif sort == "drop":
        def _drop_key(r):
            if r.price_then and float(r.price_then) > 0:
                return float(r.price_now) / float(r.price_then)
            return 1.0
        matched.sort(key=lambda r: (_drop_key(r), r.id))
    else:
        # demand: approximate with feed_position (signal join not performed here)
        matched.sort(key=lambda r: (r.feed_position if r.feed_position else 1_000_000, r.id))

    total = len(matched)
    page_ids = [r.id for r in matched[offset: offset + limit]]

    if not page_ids:
        return {
            "tracking": _tracking(db, watched),
            "attribute": attribute,
            "value": value,
            "total": total,
            "items": [],
        }

    # Load full product cards via catalog.by_ids (tenant-scoped via page_ids).
    cards = by_ids(db, page_ids)

    return {
        "tracking": _tracking(db, watched),
        "attribute": attribute,
        "value": value,
        "total": total,
        "items": cards,
    }
