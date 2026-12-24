"""Assortment on a common UTC date, with bounded complete-run evidence."""
from collections import Counter, defaultdict, OrderedDict
from datetime import date, timedelta
from itertools import groupby
from statistics import median
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.orm import Session

import auth
import report_cache
from db import get_db
from fashion_rules import classify
from freshness import as_utc
from markdown_intelligence import _quantiles
from models import ProductV2 as Product, Source, Tenant, SourceRun as Run, Variant, VariantSnapshot as Snap
from pricing import CURRENCIES, eligible, fresh_since, market
from signals import _watched

router = APIRouter(prefix="/assortment")
HISTORY = 90
BASELINE = 28
DAY = timedelta(days=1)
UNKNOWN = "Unknown"
DIMENSIONS = ("category", "subcategory", "brand", "material", "color", "silhouette")


def _coverage(db, tenant_id, selected, days, requested_scope):
    latest = (select(Run.source_id, func.max(Run.observed_on).label("latest"))
              .where(Run.source_id.in_(_watched(tenant_id)), Run.complete, Run.status == "success")
              .group_by(Run.source_id).subquery())
    stores = {}
    cutoff = fresh_since()
    for s, date, completed in db.execute(
        select(Source, latest.c.latest, Run.completed_at)
        .outerjoin(latest, Source.id == latest.c.source_id)
        .outerjoin(Run, and_(Run.source_id == Source.id, Run.observed_on == latest.c.latest))
        .where(Source.id.in_(_watched(tenant_id))).order_by(Source.canonical_url)
    ):
        country = market(s.canonical_url)
        scope = f"{country} · {s.currency}" if country and s.currency in CURRENCIES else None
        stores[s.id] = dict(id=s.id, url=s.canonical_url, latest=date, scope=scope,
                            stale=bool(date and (not completed or as_utc(completed) < cutoff)),
                            selected=not selected or s.id in selected)
    chosen = [s for s in stores.values() if s["selected"] and s["latest"]
              and (not requested_scope or requested_scope == s["scope"])]
    end = max((s["latest"] for s in chosen), default=None)
    if not end:
        return stores, None, None, {}, (tenant_id, None)
    included = [s["id"] for s in chosen if s["latest"] == end]
    dates = {sid: {} for sid in included}
    versions = []
    for sid, day, rid, completed, count in db.execute(
        select(Run.source_id, Run.observed_on, Run.id, Run.completed_at, Run.items_found).where(
            Run.source_id.in_(included), Run.complete, Run.status == "success",
            Run.observed_on.between(end - (HISTORY + BASELINE - 1) * DAY, end))
    ):
        dates[sid][day] = rid
        versions.append((sid, day, rid, completed, count))
    # Prefer the largest matched panel, then the longest span inside the window.
    counts = Counter(d for runs in dates.values() for d in runs if end - days * DAY <= d < end)
    start = min(counts, key=lambda d: (-counts[d], d), default=None)
    for sid, runs in dates.items():
        stores[sid].update(complete_days=len(runs), matched=start in runs, included=True)
    panel = tuple((sid, stores[sid]["url"], stores[sid]["scope"], stores[sid]["stale"])
                  for sid in included)
    # Categorization commits after the run. A request during that gap must
    # not freeze the unclassified view for the rest of the day.
    metadata = tuple(tuple(row) for row in db.execute(
        select(Product.source_id, func.max(Product.last_seen_at),
               func.count(Product.normalized_category), func.sum(Product.enrichment_version))
        .where(Product.source_id.in_(included)).group_by(Product.source_id).order_by(Product.source_id)
    ))
    # Different lookbacks with the same included dates and cutoff equality
    # produce the same prior, missing and recent statuses.
    boundary = end - days * DAY
    window = tuple(sorted({d for runs in dates.values() for d in runs if d >= boundary}))
    version = (db.get_bind(), tenant_id, window, boundary in window, panel, tuple(sorted(versions)), metadata)
    return stores, end, start, dates, version


def _observations(run_ids, source_ids, *columns):
    return (select(*columns).select_from(Snap)
            .join(Variant, Variant.id == Snap.variant_id)
            .join(Product, Product.id == Variant.product_id)
            .join(Source, Source.id == Product.source_id)
            .join(Run, and_(Run.id == Snap.run_id, Run.source_id == Source.id,
                            Run.observed_on == Snap.observed_on))
            .where(Snap.run_id.in_(run_ids), Source.id.in_(source_ids), Run.complete))


def _history(db, run_ids, source_ids, start):
    # Collapse sizes in SQL. Track one deterministic eligible variant for timing.
    # A switch ends follow-up, even if another size has the same selling price.
    valid = eligible(Snap)
    daily = _observations(
        run_ids, source_ids, Variant.product_id.label("pid"), Snap.observed_on.label("day"),
        func.min(case((valid, Snap.variant_id))).label("anchor"),
        func.min(case((valid, Snap.price))).label("price"),
        func.count().label("variants"),
        func.max(case((and_(valid, Snap.compare_at_price > Snap.price), 1), else_=0)).label("sale"),
    ).group_by(Variant.product_id, Snap.observed_on).subquery()
    c = daily.c
    if len(run_ids) == len(source_ids):
        # Every included store has just the common snapshot. No lag or window
        # scan is needed, but entry prices and compare-at evidence still matter.
        return (select(daily, Snap.price.label("anchor_price"), Snap.compare_at_price,
                       literal(1).label("sightings"), c.day.label("last"),
                       literal(0).label("prior"), literal(None).label("stop_day"))
                .outerjoin(Snap, and_(Snap.variant_id == c.anchor, Snap.observed_on == c.day))
                .order_by(c.pid).execution_options(yield_per=2000))

    def lag(value):
        return func.lag(value, type_=value.type).over(partition_by=c.pid, order_by=c.day)

    trail = (select(daily, Snap.price.label("anchor_price"), Snap.compare_at_price,
                    lag(c.day).label("prev_day"), lag(c.anchor).label("prev_anchor"),
                    lag(Snap.price).label("prev_price"))
             .outerjoin(Snap, and_(Snap.variant_id == c.anchor, Snap.observed_on == c.day))
             .subquery())
    r = trail.c
    elapsed = (func.julianday(r.day) - func.julianday(r.prev_day)
               if db.get_bind().dialect.name == "sqlite" else r.day - r.prev_day)
    stop = or_(elapsed != 1, r.anchor.is_(None), r.prev_anchor != r.anchor,
               r.anchor_price < r.prev_price, r.sale == 1,
               r.compare_at_price.is_(None), r.compare_at_price <= 0)
    # Keep all complete sightings in the denominators, but send at most three
    # rows per product over the wire (entry, first follow-up stop, latest).
    def per_style(expr):
        return expr.over(partition_by=r.pid)

    summary = select(
        trail, per_style(func.count()).label("sightings"),
        per_style(func.max(r.day)).label("last"),
        per_style(func.max(case((r.day == start, 1), else_=0))).label("prior"),
        per_style(func.min(case((stop, r.day)))).label("stop_day"),
    ).subquery()
    s = summary.c
    return (select(summary).where(or_(s.prev_day.is_(None), s.day == s.last, s.day == s.stop_day))
            .order_by(s.pid, s.day).execution_options(yield_per=2000))


def _color(value):
    return " ".join((value or "").split()).casefold() or None


def _products(db, run_ids, source_ids):
    # Merge color aliases after SQL collapses sizes. The same date cannot
    # supply a second sighting, even across differently spelled aliases.
    aggregate = func.group_concat if db.get_bind().dialect.name == "sqlite" else func.array_agg
    evidence = _observations(
        run_ids, source_ids, Variant.product_id, Variant.color,
        aggregate(Snap.observed_on.distinct()).label("days"),
    ).group_by(Variant.product_id, Variant.color).subquery()
    query = (select(Product.id, Product.title, Product.source_id, Product.external_id, Product.vendor,
                    Product.first_seen_at, Product.raw_category, Product.normalized_category,
                    Product.normalized_subcategory, Product.normalized_material, Product.normalized_print,
                    Product.normalized_color, evidence.c.color, evidence.c.days)
             .join(evidence, Product.id == evidence.c.product_id))
    products = {}
    colors = defaultdict(lambda: defaultdict(set))
    for row in db.execute(query.execution_options(yield_per=2000)):
        products[row.id] = row
        name = _color(row.color)
        if name:
            days = row.days
            if isinstance(days, str):
                days = map(date.fromisoformat, days.split(","))
            colors[row.id][name].update(days)
    return products, colors


def _timing(rows, verified, truncated):
    first = rows[0]
    if not verified or truncated or first.anchor is None:
        return {"state": "unmeasured"}
    if first.sale:
        return {"state": "discounted at entry"}
    if not first.compare_at_price or first.compare_at_price <= 0:
        return {"state": "unknown reference"}
    through = first.last
    if first.stop_day:
        row = rows[1]
        if (row.day == row.prev_day + DAY and row.anchor == first.anchor
                and row.anchor_price < row.prev_price):
            return dict(state="observed cut", days=(row.day - first.day).days,
                        variant=first.anchor, before=row.prev_price, after=row.anchor_price,
                        on=row.day)
        through = row.prev_day
    return dict(state="censored", days=(through - first.day).days,
                variant=first.anchor, on=through)


def _attributes(p):
    profile = classify(p) or {}
    attrs = profile.get("attributes", {})

    def attr(key):
        return attrs.get(key, {}).get("value")

    return dict(brand=p.vendor or UNKNOWN, category=p.normalized_category or UNKNOWN,
                subcategory=p.normalized_subcategory or profile.get("kind") or UNKNOWN,
                material=attr("Material") or _color(p.normalized_material) or UNKNOWN,
                silhouette=attr("Style") or attr("Cut") or attr("Fit") or UNKNOWN,
                fallback=attr("Color") or _color(p.normalized_color))


def _catalog(db, stores, dates, start, end, days):
    floor = end - (HISTORY - 1) * DAY
    ids = [rid for runs in dates.values() for day, rid in runs.items() if day >= floor]
    sources = list(dates)
    products, colors = _products(db, ids, sources)
    history_query = _history(db, ids, sources, start)
    baseline_counts = {}
    for pid, observations in groupby(db.execute(history_query), key=lambda r: r.pid):
        rows = list(observations)
        p = products[pid]
        sid = p.source_id
        store = stores[sid]
        runs = dates[sid]
        first, last = rows[0].day, rows[-1].day
        truncated = as_utc(p.first_seen_at).date() < floor
        present = last == end
        prior = bool(rows[0].prior)
        if not present and last < end - days * DAY:
            continue
        if (sid, first) not in baseline_counts:
            baseline_counts[sid, first] = sum(first - i * DAY in runs for i in range(1, BASELINE + 1))
        baseline = baseline_counts[sid, first]
        sightings = rows[0].sightings
        gap = sightings < sum(first <= d <= last for d in runs)
        recent = first > end - days * DAY
        if not present:
            status = "missing"
        elif gap or (truncated and any(floor <= d < first for d in runs)):
            status = "returning"
        elif truncated or not recent:
            status = "established"
        elif baseline < BASELINE:
            status = "baseline"
        elif sightings < 2:
            status = "pending"
        else:
            status = "confirmed new"
        attrs = _attributes(p)
        fallback = attrs.pop("fallback")
        history = {}
        for name, seen in colors.pop(pid, {}).items():
            since, until = min(seen), max(seen)
            returned = len(seen) < sum(since <= d <= until for d in runs)
            history[name] = dict(first=since, last=until, prior=start in seen,
                                 sightings=len(seen), status="missing" if until != end else
                                 "returning" if returned else "present")
        current_colors = [name for name, c in history.items() if c["last"] == last]
        prior_colors = [name for name, c in history.items() if c["prior"]]
        verified = bool(store["scope"] and not store["stale"])
        yield dict(id=pid, source_id=sid, external_id=p.external_id, title=p.title, **attrs,
                   color=sorted(current_colors) or [fallback or UNKNOWN],
                   prior_color=sorted(prior_colors) or [fallback or UNKNOWN],
                   color_history=history, first=first, last=last, truncated=truncated,
                   age=(end - first).days, sightings=sightings, baseline=baseline,
                   status=status, present=present, prior=prior,
                   variants=rows[-1].variants, price=rows[-1].price if verified and present else None,
                   scope=store["scope"], timing=_timing(rows, verified, truncated))


def _values(row, dimension, prior=False):
    if dimension == "color":
        return row["prior_color" if prior else "color"]
    return [row[dimension]]


def _mix(current, previous, matched, dimension, sources):
    now, then, paired = Counter(), Counter(), Counter()
    by_store = {sid: Counter() for sid in sources}
    for row in current:
        labels = _values(row, dimension)
        now.update(labels)
        by_store[row["source_id"]].update(labels)
        if row["source_id"] in matched:
            paired.update(labels)
    for row in previous:
        then.update(_values(row, dimension, True))
    n = sum(r["source_id"] in matched for r in current)
    result = []
    for label in sorted(now.keys() | then.keys(), key=lambda x: (-now[x], x)):
        delta = None
        if n and previous:
            delta = round(100 * (paired[label] / n - then[label] / len(previous)), 2)
        result.append(dict(label=label, count=now[label], paired=paired[label],
                           previous=then[label], delta=delta,
                           stores={sid: counts[label] for sid, counts in by_store.items()}))
    return result


def _metrics(rows):
    states = Counter(r["status"] for r in rows)
    timing = Counter(r["timing"]["state"] for r in rows)
    cuts = [r["timing"]["days"] for r in rows if r["timing"]["state"] == "observed cut"]
    # A cut on day seven is an event, a censoring on day seven supplies seven days.
    held = sum(t.get("days", -1) >= 7 + (t["state"] == "observed cut")
               for t in (r["timing"] for r in rows))
    return dict(styles=len(rows), categories=len({r["category"] for r in rows} - {UNKNOWN}),
                colors=sum(len(set(r["color"]) - {UNKNOWN}) for r in rows),
                variants=sum(r["variants"] for r in rows),
                eligible=sum(r["price"] is not None for r in rows),
                new=states["confirmed new"], pending=states["pending"],
                baseline=states["baseline"], returning=states["returning"],
                cuts=len(cuts), median_cut=median(cuts) if cuts else None,
                censored=timing["censored"], discounted=timing["discounted at entry"],
                unknown=timing["unknown reference"], unmeasured=timing["unmeasured"],
                held=held, assessed=held + sum(d <= 7 for d in cuts))


# Cache only detached values. Every request rechecks the authenticated tenant's
# active stores and complete runs, including same-day replacements and freshness.
_cache = OrderedDict()
_guard = Lock()
_builds = [Lock() for _ in range(16)]
_MAX_ROWS = 26000


def _cached(key, build, cost):
    # Serialize identical cold requests without holding the cache lock during SQL.
    with _builds[hash(key) % len(_builds)]:
        with _guard:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key][0]
        result = build()
        weight = cost(result)
        if weight <= _MAX_ROWS:
            with _guard:
                while _cache and (len(_cache) >= 24 or
                                  sum(w for _, w in _cache.values()) + weight > _MAX_ROWS):
                    _cache.popitem(last=False)
                _cache[key] = result, weight
        return result


@router.get("/summary")
def summary(response: Response, tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db)):
    totals = report_cache.counts(db, tenant_id, response)
    return {k: totals[k] for k in ("as_of", "stores", "watched", "styles", "variants", "categories")}


def default_report(db, tenant_id, response=None):
    return report_cache.load(db, tenant_id, Tenant.assortment_report,
                             lambda db, *_: _report(db, tenant_id), response)


@router.get("")
def assortment(
    response: Response,
    tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db),
    source_id: Annotated[list[int] | None, Query(max_length=100)] = None,
    days: Annotated[int, Query(ge=1, le=89)] = 28,
    dimension: Literal["category", "subcategory", "brand", "material", "color", "silhouette"] = "category",
    category: str | None = None, subcategory: str | None = None, brand: str | None = None,
    material: str | None = None, color: str | None = None, silhouette: str | None = None,
    scope: str | None = None, status: str | None = None, timing: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    if (days == 28 and dimension == "category" and offset == 0 and limit == 25
            and not any((source_id, category, subcategory, brand, material, color, silhouette, scope, status, timing))):
        return default_report(db, tenant_id, response)
    return _report(db, tenant_id, source_id, days, dimension, category, subcategory, brand,
                   material, color, silhouette, scope, status, timing, offset, limit)


def _report(db, tenant_id, source_id=None, days=28, dimension="category", category=None,
            subcategory=None, brand=None, material=None, color=None, silhouette=None,
            scope=None, status=None, timing=None, offset=0, limit=25):
    stores, end, start, dates, version = _coverage(db, tenant_id, source_id, days, scope)
    selected = list(dates)
    matched = {sid for sid in selected if stores[sid]["matched"]}
    filters = dict(category=category, subcategory=subcategory, brand=brand, material=material,
                   color=color, silhouette=silhouette)
    options = {key: set() for key in DIMENSIONS}
    current, previous, missing = [], [], []
    groups = defaultdict(list)
    store_rows = defaultdict(list)
    prices = defaultdict(list)
    if selected:
        rows = _cached(
            ("catalog", version),
            lambda: tuple(_catalog(db, stores, dates, start, end, days)),
            lambda rows: sum(max(1, len(r["color_history"])) for r in rows),
        )
        for row in rows:
            for key in DIMENSIONS:
                options[key].update(_values(row, key))
                if row["prior"]:
                    options[key].update(_values(row, key, True))
            if any(value and value not in _values(row, key)
                   for key, value in filters.items() if key != "color"):
                continue
            sid = row["source_id"]
            if row["prior"] and (not color or color in row["prior_color"]):
                previous.append(row)
            if color and color not in row["color"]:
                continue
            if not row["present"]:
                missing.append(row)
                continue
            current.append(row)
            groups[row["category"]].append(row)
            store_rows[sid].append(row)
            if row["price"] is not None:
                prices[row["scope"]].append(float(row["price"]))
    for sid in selected:
        rows = store_rows[sid]
        store_prices = [float(r["price"]) for r in rows if r["price"] is not None]
        stores[sid].update(metrics=_metrics(rows), prices=_quantiles(store_prices))
    detail = missing if status == "missing" else current
    if status:
        detail = [r for r in detail if r["status"] == status]
    if timing:
        detail = [r for r in detail if r["timing"]["state"] == timing]
    detail.sort(key=lambda r: (-r["first"].toordinal(), r["id"]))
    return dict(as_of=end, since=start, stores=list(stores.values()), matched=len(matched),
                current_matched=sum(r["source_id"] in matched for r in current),
                previous=len(previous), missing=len(missing), metrics=_metrics(current),
                mix=_mix(current, previous, matched, dimension, selected),
                by_category=[dict(category=k, **_metrics(v)) for k, v in sorted(groups.items())],
                prices=[dict(scope=k, count=len(v), **_quantiles(v)) for k, v in sorted(prices.items())],
                options={key: sorted(values) for key, values in options.items()},
                total=len(detail), items=detail[offset:offset + limit])
