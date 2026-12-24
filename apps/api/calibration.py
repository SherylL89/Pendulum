"""Tenant-only calibration. No global read or publication path is enabled."""
from collections import defaultdict
from datetime import timedelta, timezone
from math import atanh, isclose, sqrt, tanh
from statistics import StatisticsError, correlation
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import get_db
from derived import demand_signals, transitions
from models import ConnectedStore, OwnSale, ProductV2, Source, Variant

router = APIRouter()
MIN_GLOBAL_TENANTS = 5


def summarize(samples):
    n = len(samples)
    r = interval = None
    if n >= 2:
        try:
            r = max(-1., min(1., correlation([x for x, _, _ in samples], [y for _, y, _ in samples])))
        except StatisticsError:  # constant velocity or quantity
            pass
    if n > 3 and r is not None and not isclose(abs(r), 1):
        margin = 1.96 / sqrt(n - 3)
        interval = [tanh(atanh(r) + offset) for offset in (-margin, margin)]
    groups = []
    for level in ("low", "medium", "high"):
        units = [y for _, y, confidence in samples if confidence == level]
        if units:
            groups.append(dict(confidence=level, mean_units=sum(units) / len(units), samples=len(units)))
    points = [dict(velocity=x, units=y) for x, y, _ in samples]
    return dict(correlation=r, sample_size=n, confidence_interval=interval, groups=groups, points=points)


def calculate(db, store, through, storefront):
    # Both views use only complete variant snapshots. Resolve custom storefronts
    # from Shopify's authenticated shop response, never from a tenant-supplied URL.
    hosts = {store.shop_domain, storefront.lower().removeprefix("www.")}
    sources = [sid for sid, url in db.execute(select(Source.id, Source.canonical_url)
               .where(Source.platform == "shopify"))
               if (urlsplit(url).hostname or "").removeprefix("www.") in hosts]
    if not sources:
        return summarize([])
    since = through - timedelta(days=59)
    units = defaultdict(int)
    sales = (select(ProductV2.id, OwnSale.ordered_at, OwnSale.quantity).select_from(OwnSale)
             .join(ProductV2, ProductV2.external_id == OwnSale.product_external_id)
             .join(Variant, (Variant.product_id == ProductV2.id) &
                   (Variant.external_id == OwnSale.variant_external_id))
             .where(OwnSale.tenant_id == store.tenant_id, ProductV2.source_id.in_(sources),
                    OwnSale.ordered_at >= since))
    for pid, timestamp, quantity in db.execute(sales):
        day = timestamp.astimezone(timezone.utc).date() if timestamp.tzinfo else timestamp.date()
        units[pid, day] += quantity

    t, s = transitions.c, demand_signals.c
    flips = defaultdict(int)
    for pid, day in db.execute(select(t.product_id, t.observed_on).where(
            t.source_id.in_(sources), t.event_type == "sellout", t.observed_on >= since.date())):
        flips[pid, day] += 1
    # Take the latest non-overlapping 14-day windows per product, including zero sales.
    signals = select(demand_signals).where(
        s.source_id.in_(sources), s.signal_type.in_(["sellout", "demand"]),
        s.window_start > since.date(), s.observed_on < through.date()
    ).order_by(s.observed_on.desc(), s.signal_type)
    samples, starts = [], {}
    for row in db.execute(signals):
        pid = row.product_id
        if pid in starts and row.observed_on >= starts[pid]:
            continue
        starts[pid] = row.window_start
        keys = [(pid, row.window_start + timedelta(days=i)) for i in range(14)]
        samples.append((sum(flips[k] for k in keys) / 14, sum(units[k] for k in keys), row.confidence))
    return summarize(samples)


@router.get("/calibration/results")
def results(db: Session = Depends(get_db)):
    store = db.scalar(select(ConnectedStore))
    if not store:
        raise HTTPException(404, "Connect a Shopify store first.")
    return store.calibration or summarize([])
