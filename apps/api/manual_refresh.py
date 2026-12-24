"""On-demand collection for the requesting team's active stores only."""
import logging
from threading import BoundedSemaphore
from time import time
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

import billing
import derived
import enrich
import scraper
import signals
from auth import current_tenant
from db import SessionLocal, get_db
from models import Source, Tenant

router = APIRouter(prefix="/watchlists/refresh")
log = logging.getLogger(__name__)
# One large feed at a time per API process. Cron still runs independently.
_capacity = BoundedSemaphore(1)


def _state(tenant):
    job = tenant.watchlist_refresh or {"status": "idle"}
    if job["status"] == "running" and time() - job["updated"] > 1800:
        return job | {"status": "interrupted"}
    return job


@router.get("")
def status(tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    return _state(db.get(Tenant, tenant_id))


@router.post("", status_code=202)
def start(tasks: BackgroundTasks, tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    tenant = billing.lock_tenant(db, tenant_id)
    previous = _state(tenant)
    if previous["status"] == "running":
        return previous
    if time() - previous.get("updated", 0) < 60:
        raise HTTPException(429, "Please wait a minute between refreshes.")
    ids = list(db.scalars(select(Source.id).where(Source.id.in_(signals._watched(tenant_id)),
                          Source.status == "active", Source.platform == "shopify").order_by(Source.id)))
    if not ids:
        raise HTTPException(422, "Add an active Shopify store to your watchlist first.")
    if not _capacity.acquire(blocking=False):
        raise HTTPException(503, "The collector is busy. Please try again in a few minutes.")
    try:
        job = dict(id=uuid4().hex, status="running", updated=time(), total=len(ids),
                   done=0, succeeded=0, products=0, incomplete=[])
        tenant.watchlist_refresh = job
        db.commit()
        tasks.add_task(_run, tenant_id, ids, job)
        return job
    except Exception:
        _capacity.release()
        raise


def _save(tenant_id, job):
    with SessionLocal(tenant_id=tenant_id) as db:
        tenant = billing.lock_tenant(db, tenant_id)
        if not tenant or (tenant.watchlist_refresh or {}).get("id") != job["id"]:
            return False
        tenant.watchlist_refresh = job | {"updated": time()}
        db.commit()
        return True


def _run(tenant_id, ids, job):
    job = dict(job)
    try:
        for source_id in ids:
            with SessionLocal(tenant_id=tenant_id) as db:
                url = db.scalar(select(Source.canonical_url).where(
                    Source.id == source_id, Source.id.in_(signals._watched(tenant_id)),
                    Source.status == "active", Source.platform == "shopify"))
            if url:
                try:
                    result = scraper._collect({"url": url + "/products.json"})
                    if result["complete"]:
                        job["succeeded"] += 1
                        job["products"] += result["items"]
                        enrich.categorize_new(source_id)
                    else:
                        job["incomplete"].append(url)
                except Exception:
                    log.exception("Manual refresh error for source %s", source_id)
                    job["incomplete"].append(url)
            job["done"] += 1
            if not _save(tenant_id, job):
                return
        job["status"] = "success" if job["succeeded"] == len(ids) else "partial"
        if not job["succeeded"]:
            job["status"] = "failed"
        elif not derived.refresh() or job["incomplete"]:
            job["status"] = "partial"
    except Exception:
        log.exception("Manual refresh interrupted")
        job["status"] = "interrupted"
    finally:
        try:
            _save(tenant_id, job)
        finally:
            _capacity.release()
