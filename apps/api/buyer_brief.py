"""Read-only buyer review queue. No agent call, persisted report or delivery."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from urllib.parse import quote, urlsplit

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from freshness import MAX_AGE, as_utc
from models import ProductV2 as Product, Source, SourceRun as Run, Variant, VariantSnapshot as Snap
from pricing import CURRENCIES, market
from signals import _watched

PILOT = {
    "dissh.com": "DISSH", "aninebing.com": "ANINE BING", "staud.clothing": "STAUD",
    "veronicabeard.com": "Veronica Beard", "thefrankieshop.com": "The Frankie Shop",
}
LIMIT = 5
DAY = timedelta(days=1)


def _rows(run_ids):
    # Join both sides of the run/source and date relationships. Use separate
    # variant IDs even when two colors have identical size labels.
    return (select(Product.source_id, Product.id.label("product_id"), Variant.id.label("variant_id"),
                   Snap.id.label("snapshot_id"), Snap.run_id, Snap.observed_on, Snap.price,
                   Snap.compare_at_price, Snap.available)
            .select_from(Snap).join(Variant, Variant.id == Snap.variant_id)
            .join(Product, Product.id == Variant.product_id)
            .join(Run, and_(Run.id == Snap.run_id, Run.source_id == Product.source_id,
                            Run.observed_on == Snap.observed_on))
            .where(Run.id.in_(run_ids), Run.complete, Run.status == "success")
            .order_by(Product.source_id, Product.id, Variant.id, Snap.observed_on.desc()))


def _path(rows, end):
    path = []
    for row in rows:
        if row.observed_on != end - len(path) * DAY or not row.available or row.price <= 0:
            break
        path.append(row)
    return path[::-1]


def _rank(path):
    first, last = path[0], path[-1]
    return (len(path) != 8, last.price / first.price, -len(path), first.product_id, first.variant_id)


def _point(r):
    return {"date": r.observed_on, "run_id": r.run_id, "snapshot_id": r.snapshot_id,
            "price": str(r.price), "available": r.available,
            "compare_at": str(r.compare_at_price) if r.compare_at_price and r.compare_at_price > 0 else None}


def _items(db, paths, runs, stores):
    """Resolve every displayed price back to a scoped snapshot. Fail closed on a concurrent change."""
    if not paths:
        return []
    ids = [p[-1].variant_id for p in paths]
    check = defaultdict(list)
    for r in db.execute(_rows(runs).where(Variant.id.in_(ids))):
        check[r.variant_id].append(r)
    details = {r.id: r for r in db.execute(
        select(Variant.id, Variant.sku, Variant.color, Variant.size, Product.title, Product.handle)
        .join(Product, Product.id == Variant.product_id).where(Variant.id.in_(ids)))}
    items = []
    for path in paths:
        first, last = path[0], path[-1]
        if _path(check[last.variant_id], last.observed_on) != path:
            continue
        info, store = details[last.variant_id], stores[last.source_id]
        drop = ((first.price - last.price) * 100 / first.price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        handle = info.handle
        root = store["url"].rstrip("/")
        url = (root + "/products/" + quote(handle, safe="")
               if handle and handle not in (".", "..") and root.startswith("https://") else None)
        items.append({
            "product_id": last.product_id, "title": info.title, "source": store["url"],
            "url": url, "currency": store["currency"], "market": store["market"],
            "variant_id": last.variant_id, "sku": info.sku, "size": info.size, "color": info.color,
            "days": len(path) - 1, "weekly": len(path) == 8,
            "drop_pct": "<0.01" if drop == 0 else ">99.99" if drop == 100 else str(drop), "path": [_point(r) for r in path],
            "reason": "The same in-stock variant costs less than at the start of the week."
                      if len(path) == 8 else "A shorter continuous price history shows a drop.",
            "next_check": "Verify the size, checkout price and offer terms before reviewing your own price."
                          if len(path) == 8 else "Recheck after a full week of consecutive eligible observations.",
        })
    return items


def build(db: Session, tenant_id: int, panel="pilot", *, now=None):
    now = now or datetime.now(timezone.utc)
    sources = db.scalars(select(Source).where(Source.id.in_(_watched(tenant_id))).order_by(Source.id)).all()
    stores, missing = {}, set(PILOT.values())
    for source in sources:
        host = (urlsplit(source.canonical_url).hostname or "").removeprefix("www.")
        name = PILOT.get(host)
        if not name and panel == "pilot":
            continue
        missing.discard(name)
        stores[source.id] = {"url": source.canonical_url, "name": name or host,
                             "market": market(source.canonical_url), "currency": source.currency,
                             "status": "Inactive store" if source.status != "active" else None,
                             "weekly_variants": 0, "short_variants": 0, "excluded_variants": 0,
                             "drops": 0, "latest": None}
    recent = defaultdict(list)
    for run in db.execute(select(Run.source_id, Run.id, Run.observed_on, Run.completed_at)
                          .where(Run.source_id.in_(stores), Run.complete, Run.status == "success",
                                 Run.observed_on <= now.date(), Run.completed_at <= now)
                          .order_by(Run.observed_on.desc())):
        recent[run.source_id].append(run)
    runs = []
    for sid, store in stores.items():
        latest = recent[sid][0] if recent[sid] else None
        store["latest"] = latest.observed_on if latest else None
        if store["status"]:
            continue
        if not latest:
            store["status"] = "No complete observation"
        elif as_utc(latest.completed_at) < now - MAX_AGE:
            store["status"] = "Stale observation"
        elif not store["market"]:
            store["status"] = "Unverified market"
        elif store["currency"] not in CURRENCIES:
            store["status"] = "Unknown currency"
        elif store["market"] != "US" or store["currency"] != "USD":
            store["status"] = "Outside US/USD panel"
        else:
            runs.extend(r.id for r in recent[sid] if r.observed_on >= latest.observed_on - 7 * DAY)

    best = {}
    excluded = defaultdict(int)
    if runs:
        rows = db.execute(_rows(runs).execution_options(yield_per=1024))
        for _, variants in groupby(rows, key=lambda r: r.variant_id):
            history = list(variants)
            last = history[0]
            store = stores[last.source_id]
            path = _path(history, store["latest"])
            key = "weekly_variants" if len(path) == 8 else "short_variants" if len(path) >= 2 else "excluded_variants"
            store[key] += 1
            if len(path) < 2:
                excluded[last.product_id] += 1
            if len(path) < 2 or last.price >= path[0].price:
                continue
            previous = best.get(last.product_id)
            if previous is None or _rank(path) < _rank(previous):
                best[last.product_id] = path
    for path in best.values():
        stores[path[-1].source_id]["drops"] += 1
    for store in stores.values():
        if not store["status"]:
            store["status"] = ("Weekly evidence" if store["weekly_variants"] else
                               "Short history only" if store["short_variants"] else "Insufficient history")
    ranked = sorted(best.values(), key=_rank)
    items = _items(db, ranked[:LIMIT], runs, stores)
    for item in items:
        item["excluded_variants"] = excluded[item["product_id"]]
    weekly = sum(len(path) == 8 for path in ranked)
    state = ("review" if weekly else "short_history" if ranked else
             "no_action" if any(s["weekly_variants"] for s in stores.values()) else "insufficient_history")
    if len(items) != min(len(ranked), LIMIT):
        state, items = "evidence_changed", []
    return {"state": state, "panel": panel, "stores": list(stores.values()),
            "missing_pilot": sorted(missing) if panel == "pilot" else [],
            "outside_panel": len(sources) - len(stores), "weekly_drops": weekly,
            "short_drops": len(ranked) - weekly, "omitted": len(ranked) - len(items), "items": items}
