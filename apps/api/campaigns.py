"""Read-only promotional evidence from tenant mail. Never infer a store from a sender label."""
import calendar
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, func, select, tuple_
from sqlalchemy.orm import Session, aliased

import auth
from db import get_db
from models import Newsletter, ProductV2, Source, SourceRun, Variant, VariantSnapshot
from pricing import eligible, market
from signals import _watched

router = APIRouter(prefix="/campaigns")

MONEY = r"(?:(?:US|CA|AU)?[$£€]|USD|EUR|GBP|CAD|AUD)\s?\d+(?:[.,]\d+)?"
AMOUNT = rf"(?:\d{{1,3}}(?:\.\d+)?\s?%|{MONEY})"
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|{MONTH} \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?|today|tonight|tomorrow|(?:this )?weekend|(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day)"
CATEGORY = r"dresses|tops|skirts|denim|jeans|trousers|pants|shirts|shorts|outerwear|jackets|coats|knitwear|sweaters|shoes|footwear|bags|accessories|swimwear|activewear|sale items|select(?:ed)? styles|new arrivals"
RULES = {
    "codes": r"\b(?:use |enter |with )?(?:promo |discount |coupon )?code(?: *[:\-] *| (?:is )?)(?!(?:is|at|required|needed|necessary|for|valid|expires|applies|to|below)\b)([a-z0-9][a-z0-9_-]{2,31})\b",
    "discounts": rf"(?<![\w.])(?:(?:up to|extra|additional) )?(?:{AMOUNT}(?:\s?[-–]\s?{AMOUNT})? ?(?:off|discount)\b|save (?:up to )?{AMOUNT})",
    "shipping": rf"\bfree (?:standard |express )?(?:shipping|delivery)(?: (?:on |for )?(?:all )?(?:orders? )?(?:of |over |above |from |at least |of at least )?{MONEY}(?:\+| or more)?)?",
    "windows": rf"\b(?:(?:from|starts?|ends?|through|until|expires?|valid)(?: on)? )?{DATE}(?:\s?(?:to|through|until|[-–—])\s?(?:{DATE}|\d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?))?(?: (?:at |by )?\d{{1,2}}(?::\d{{2}})?\s?[ap]m(?: [PECM][DS]?T)?)?\b|\b\d+[- ]hours?\b",
    "membership": r"\b(?:(?:VIP|rewards?|loyalty|club) )?members?[- ]only\b|\b(?:exclusive to|for) (?:VIP |rewards? )?members\b|\b(?:VIP only|membership required|subscribers? only|new customers? only)\b",
    "exclusions": r"\b(?:excludes?|excluding|except|exclusions?|not valid (?:on|with)|cannot be combined)[^.!?;\n]{0,140}",
    "sitewide": r"\b(?:site[- ]?wide|store[- ]?wide|everything|entire (?:site|store|order))\b",
    "categories": rf"\b(?:on |shop |off |all |select(?:ed)? )(?:all |select(?:ed)? )?({CATEGORY})\b|\b({CATEGORY}) (?=sale\b)",
}
MARKETS = {
    "US": r"(?-i:US|USA|U\.S\.A?)|United States",
    "GB": r"(?-i:UK|GB)|United Kingdom",
    "AU": r"(?-i:AU)|Australia",
    "CA": r"(?-i:CA)|Canada",
}
LINK = re.compile(r'(?:^|[\s"(<])https://([a-zA-Z0-9.-]+)/products/([\w-]+)/?(?=$|[?#\s"<>)])')
MAX_TEXT = 64000


def _matches(pattern, text):
    values = {}
    for match in re.finditer(pattern, text, re.I):
        value = next((v for v in match.groups() if v), match[0]).strip()
        values.setdefault(value.casefold(), value)
        if len(values) == 12:
            break
    return list(values.values())


def extract(message):
    raw = message.subject + "\n" + message.body
    text = re.sub(r"[^\S\n]+", " ", raw[:MAX_TEXT])
    terms = {key: _matches(pattern, text) for key, pattern in RULES.items()}
    if not (terms["codes"] or terms["discounts"] or terms["shipping"]
            or re.search(r"\b(?:sale|clearance|buy one get one|bogo|flash deal)\b", text, re.I)
            or message.kind == "Sales Promotions"):
        return None
    terms["markets"] = [key for key, token in MARKETS.items()
                        if re.search(rf"\b(?:{token})(?: only|\s+(?:orders|customers|residents|market|stores))\b"
                                     rf"|\b(?:valid in|available in|ships to|market:|in) (?:the )?(?:{token})(?!\w)",
                                     text, re.I)]
    warnings = []
    if len(raw) > MAX_TEXT or any(len(values) == 12 for values in terms.values()):
        warnings.append("Extraction limit reached. Check the full message.")
    if len(terms["markets"]) != 1:
        warnings.append("Market unclear. Currency alone cannot establish location.")
    if len(terms["codes"]) > 1 or len(terms["discounts"]) > 1:
        warnings.append("Multiple offers may have different conditions.")
    if terms["sitewide"] and terms["categories"]:
        warnings.append("Mixed scope. Check which items qualify.")
    elif not terms["sitewide"] and not terms["categories"]:
        warnings.append("Item scope unclear.")
    if not terms["windows"]:
        warnings.append("No offer window detected.")
    if not (terms["codes"] or terms["discounts"] or terms["shipping"]):
        warnings.append("Possible promotion only. No specific offer detected.")
    return {"terms": terms, "warnings": warnings}


def _signature(message, terms):
    # Weak signals alone (e.g. a generic shipping footer) need a matching subject.
    subject = "" if terms["codes"] or (terms["discounts"] and (
        terms["sitewide"] or terms["categories"])) else message.subject.casefold().strip()
    return (message.brand.strip().casefold(), subject,
            tuple(tuple(sorted(v.casefold() for v in values)) for values in terms.values()))


@router.get("")
def campaigns(month: str | None = None, tenant_id: int = Depends(auth.current_tenant),
              db: Session = Depends(get_db)):
    month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    try:
        first = date.fromisoformat(month + "-01")
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise ValueError
        days = calendar.monthrange(first.year, first.month)[1]
        stop = first + timedelta(days=days)
    except (ValueError, OverflowError):
        raise HTTPException(422, "Choose a valid calendar month.")
    rows = db.scalars(select(Newsletter).where(
        Newsletter.tenant_id == tenant_id, Newsletter.received_at >= first,
        Newsletter.received_at < stop).order_by(Newsletter.received_at, Newsletter.id))
    groups, latest, senders = [], {}, {}
    for message in rows:
        stats = senders.setdefault(message.brand.strip().casefold(), {
            "brand": message.brand, "messages": 0, "promotional": 0, "campaigns": 0})
        stats["messages"] += 1
        result = extract(message)
        if not result:
            continue
        stats["promotional"] += 1
        key = _signature(message, result["terms"])
        group = latest.get(key)
        day = message.received_at.date()
        if not group or (day - group["day"]).days >= 7:
            group = latest[key] = {"day": day, "brand": stats["brand"], "messages": [], **result}
            groups.append(group)
            stats["campaigns"] += 1
        group["messages"].append({"id": message.id, "subject": message.subject,
                                  "received_at": message.received_at})
    return {"month": month, "days": days, "senders": list(senders.values()), "items": groups[::-1]}


def _prices(db, tenant_id, message, terms):
    """Only exact HTTPS product URLs and consecutive complete observations inside ±2 UTC dates."""
    if len(terms["markets"]) != 1 or len(message.subject + "\n" + message.body) > MAX_TEXT:
        return {"state": "market", "changes": []}
    links = set(LINK.findall(message.subject + "\n" + message.body))
    if not links or len(links) > 50:
        return {"state": "link", "changes": []}
    stores = db.scalars(select(Source).where(Source.id.in_(_watched(tenant_id)), Source.status == "active"))
    pairs = [(store.id, handle) for store in stores for host, handle in links
             if store.canonical_url.rstrip("/").lower() == "https://" + host.lower()
             and market(store.canonical_url) == terms["markets"][0]]
    if not pairs:
        return {"state": "link", "changes": []}

    # Handles can be reused on relists. A URL must identify exactly one product.
    products = (select(func.min(ProductV2.id))
                .where(tuple_(ProductV2.source_id, ProductV2.handle).in_(pairs))
                .group_by(ProductV2.source_id, ProductV2.handle)
                .having(func.count(ProductV2.id) == 1))
    matched = db.scalars(products).all()
    if not matched:
        return {"state": "link", "changes": []}
    previous, current = aliased(VariantSnapshot), aliased(VariantSnapshot)
    before, after = aliased(SourceRun), aliased(SourceRun)
    day = message.received_at.date()
    query = (select(ProductV2.id, ProductV2.title, Variant.id.label("variant"), Variant.size,
                    Variant.color, Source.currency, Source.canonical_url,
                    previous.observed_on.label("start"), current.observed_on.label("end"),
                    previous.price.label("old"), current.price.label("new"))
             .select_from(ProductV2).join(Source, Source.id == ProductV2.source_id)
             .join(Variant, Variant.product_id == ProductV2.id)
             .join(previous, previous.variant_id == Variant.id)
             .join(current, current.variant_id == Variant.id)
             .where(ProductV2.id.in_(matched),
                    previous.observed_on >= day - timedelta(days=2),
                    current.observed_on <= day + timedelta(days=2),
                    current.observed_on > previous.observed_on,
                    eligible(previous), eligible(current))
             .order_by(current.observed_on, Variant.id))
    for run, snapshot in ((before, previous), (after, current)):
        query = query.join(run, and_(run.id == snapshot.run_id, run.source_id == Source.id,
                                    run.observed_on == snapshot.observed_on, run.complete,
                                    run.status == "success"))
    changes = []
    comparable = 0
    for row in db.execute(query):
        if (row.end - row.start).days != 1:
            continue
        comparable += 1
        if row.old != row.new and len(changes) < 10:
            changes.append({**row._mapping, "old": str(row.old), "new": str(row.new)})
    return {"state": "compared" if comparable else "history", "comparisons": comparable,
            "changes": changes}


@router.get("/{message_id}")
def detail(message_id: int, tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db)):
    message = db.scalar(select(Newsletter).where(Newsletter.id == message_id,
                                                 Newsletter.tenant_id == tenant_id))
    result = extract(message) if message else None
    if not result:
        raise HTTPException(404, "Campaign not found.")
    return {**result, "body": message.body, "subject": message.subject,
            "prices": _prices(db, tenant_id, message, result["terms"])}
