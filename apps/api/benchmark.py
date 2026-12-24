"""Compare one tenant's latest sales export with watched products in the same period."""

import csv
import io
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from statistics import correlation, median

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from rapidfuzz import fuzz, process, utils
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

import auth
from db import get_db
from derived import demand_signals
from models import BenchmarkData, BenchmarkUpload, ProductV2, SourceRun, Variant, VariantSnapshot
from signals import _watched

router = APIRouter(prefix="/benchmark")
FIELDS = ["product_name", "sku", "quantity_sold", "revenue", "date"]
MAX_BYTES = 5 * 1024 * 1024


def parse_sales(raw: bytes):
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Use a CSV no larger than 5 MB.")
    rows = []
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if [v.strip() for v in next(reader, [])] != FIELDS:
            raise HTTPException(422, "Expected columns in order: " + ", ".join(FIELDS))
        for values in reader:
            if not values:
                continue
            if len(rows) >= 10000:
                raise HTTPException(422, "Use at most 10,000 sales rows.")
            try:
                name, sku, quantity, revenue, day = (v.strip() for v in values)
                if (not 1 <= len(name) <= 255 or not 1 <= len(sku) <= 120
                        or any("\x00" in v for v in values)
                        or not re.fullmatch(r"[0-9]{1,9}", quantity)
                        or not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,2})?", revenue)
                        or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)):
                    raise ValueError
                rows.append(dict(product_name=name, sku=sku, quantity=int(quantity),
                                 revenue=Decimal(revenue), date=date.fromisoformat(day)))
            except ValueError:
                raise HTTPException(422, f"Check product, SKU, quantity, revenue and date on line {reader.line_num}.")
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(422, "Use a valid UTF-8 CSV.")
    if not rows:
        raise HTTPException(422, "Add at least one sales row.")
    return rows


@router.post("/upload", status_code=201)
def upload(file: UploadFile, tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db)):
    rows = parse_sales(file.file.read(MAX_BYTES + 1))
    batch = BenchmarkUpload(tenant_id=tenant_id, filename=(file.filename or "sales.csv")[:255],
                            row_count=len(rows), status="complete")
    db.add(batch)
    db.flush()
    db.add_all(BenchmarkData(tenant_id=tenant_id, upload_id=batch.id, **row) for row in rows)
    result = {"id": batch.id, "row_count": batch.row_count, "status": batch.status}
    db.commit()
    return result


def catalog(db, tenant_id, start, end):
    # A zero is meaningful only for products actually observed during this period.
    observed = (select(Variant.product_id).join(VariantSnapshot, VariantSnapshot.variant_id == Variant.id)
                .join(SourceRun, SourceRun.id == VariantSnapshot.run_id)
                .where(SourceRun.complete, VariantSnapshot.observed_on.between(start, end)))
    sig = demand_signals.c
    counts = (select(sig.product_id, func.count(distinct(sig.observed_on)).label("days"))
              .where(sig.observed_on.between(start, end), sig.signal_type.in_(["demand", "sellout"]))
              .group_by(sig.product_id).subquery())
    return db.execute(
        select(ProductV2.id, ProductV2.title, ProductV2.vendor, func.coalesce(counts.c.days, 0).label("days"))
        .outerjoin(counts, counts.c.product_id == ProductV2.id)
        .where(ProductV2.source_id.in_(_watched(tenant_id)), ProductV2.id.in_(observed))
    ).all()


def compare_products(sales, products):
    # The export has no separate brand column. Accept either title or brand + title,
    # skipping ties between products rather than assigning sales to an arbitrary brand.
    choices = []
    for product in products:
        for label in (product.title, f"{product.vendor or ''} {product.title}"):
            choices.append(utils.default_process(label))
    totals = defaultdict(int)
    unmatched = 0
    for name, units in sales:
        hits = process.extract(utils.default_process(name), choices, scorer=fuzz.token_sort_ratio,
                               score_cutoff=85, limit=3)
        if not hits or any(h[1] == hits[0][1] and h[2] // 2 != hits[0][2] // 2 for h in hits):
            unmatched += 1
            continue
        totals[hits[0][2] // 2] += units

    items = []
    for index, units in totals.items():
        p = products[index]
        items.append(dict(product_id=p.id, product=p.title, brand=p.vendor, signal_days=p.days,
                          actual_sales=units, match=None))
    items.sort(key=lambda item: (-item["signal_days"], item["product"]))
    days = [i["signal_days"] for i in items]
    units = [i["actual_sales"] for i in items]
    r = accuracy = None
    if len(set(days)) > 1 and len(set(units)) > 1:
        r = round(correlation(days, units), 3)
        typical_days, typical_units = median(days), median(units)
        for item in items:
            item["match"] = (item["signal_days"] > typical_days) == (item["actual_sales"] > typical_units)
        accuracy = round(100 * sum(i["match"] for i in items) / len(items), 1)
    return dict(items=items, unmatched=unmatched, correlation=r, accuracy=accuracy)


@router.get("/compare")
def compare(tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db)):
    batch = db.scalar(select(BenchmarkUpload).where(BenchmarkUpload.tenant_id == tenant_id)
                      .order_by(BenchmarkUpload.id.desc()).limit(1))
    if not batch:
        return {"upload": None}
    data = BenchmarkData
    scope = (data.tenant_id == tenant_id, data.upload_id == batch.id)
    start, end = db.execute(select(func.min(data.date), func.max(data.date)).where(*scope)).one()
    sales = db.execute(select(data.product_name, func.sum(data.quantity)).where(*scope)
                       .group_by(data.product_name)).all()
    return {"upload": {"filename": batch.filename, "row_count": batch.row_count, "start": start, "end": end},
            **compare_products(sales, catalog(db, tenant_id, start, end))}
