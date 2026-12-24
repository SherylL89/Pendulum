"""Incremental Shopify order imports. Commit the cursor and calibration with the lines."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql, sqlite

import calibration
from db import SessionLocal
from models import ConnectedStore, OwnSale
from shopify_oauth import domain, token_headers


def pages(client, base, start, end):
    params = dict(status="any", limit=250, created_at_min=start.isoformat(), created_at_max=end.isoformat(),
                  fields="created_at,line_items,cancelled_at,test")
    seen = set()
    while True:
        response = client.get(base + "/orders.json", params=params).raise_for_status()
        yield response.json()["orders"]
        link = response.links.get("next")
        if not link:
            return
        # Only reuse the cursor. Never forward credentials to a Link header URL.
        cursor = parse_qs(urlsplit(link["url"]).query)["page_info"][0]
        if cursor in seen:
            raise ValueError("Repeated Shopify cursor")
        seen.add(cursor)
        params = dict(page_info=cursor, limit=250)


def lines(orders, tid):
    for order in orders:
        if order.get("test") or order.get("cancelled_at"):
            continue
        ordered = datetime.fromisoformat(order["created_at"]).astimezone(timezone.utc)
        for line in order["line_items"]:
            if line.get("product_id") is None or line.get("variant_id") is None:
                continue
            yield dict(tenant_id=tid, line_item_id=str(line["id"]), ordered_at=ordered,
                       product_external_id=str(line["product_id"]), variant_external_id=str(line["variant_id"]),
                       quantity=line["quantity"], revenue=Decimal(line["price"]) * line["quantity"]
                       - Decimal(line.get("total_discount", "0")))


def sync_store(tid):
    with SessionLocal(tenant_id=tid) as db:
        store = db.scalar(select(ConnectedStore).with_for_update())
        if not store:
            return False
        end = datetime.now(timezone.utc).replace(microsecond=0)
        start = store.last_synced_at or end - timedelta(days=59)
        if not start.tzinfo:
            start = start.replace(tzinfo=timezone.utc)
        base = f"https://{domain(store.shop_domain)}/admin/api/2024-01"
        dialect = postgresql if db.get_bind().dialect.name == "postgresql" else sqlite
        insert = dialect.insert(OwnSale.__table__).on_conflict_do_nothing(index_elements=["tenant_id", "line_item_id"])
        try:
            with db.begin_nested(), httpx.Client(headers=token_headers(store), timeout=30) as client:
                shop = client.get(base + "/shop.json", params={"fields": "domain"}).raise_for_status()
                storefront = shop.json()["shop"]["domain"]
                for orders in pages(client, base, start, end):
                    batch = list(lines(orders, tid))
                    if batch:
                        db.execute(insert, batch)
                store.calibration = calibration.calculate(db, store, end, storefront)
                store.last_synced_at = end
                store.status = "synced"
        except Exception:
            store.status = "failed"
            db.commit()
            raise
        db.commit()
        return True


def sync_all():
    with SessionLocal() as db:
        query = ("SELECT * FROM digest_tenant_ids()" if db.get_bind().dialect.name == "postgresql"
                 else "SELECT id FROM tenants")
        tenants = list(db.scalars(text(query)))
    synced = failed = 0
    for tid in tenants:
        try:
            synced += int(sync_store(tid))
        except Exception:
            failed += 1
    return {"status": "failed" if failed else "success", "synced": synced, "failed": failed}
