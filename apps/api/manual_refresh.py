"""On-demand collection for the requesting team's active stores only."""
import logging
import threading
from threading import BoundedSemaphore
from time import time
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

import collection_policy as policy
import billing
import derived
import enrich
import scraper
import report_cache
import signals
from auth import current_tenant
from db import SessionLocal, get_db
from models import Source, SourceRun, Tenant, Watchlist, WatchlistSource

router = APIRouter(prefix="/watchlists/refresh")
log = logging.getLogger(__name__)
# One large feed at a time per API process. Cron still runs independently.
_capacity = BoundedSemaphore(1)

# Track sources currently being collected by any job (full or single-store).
# Prevents a manual retry from colliding with a cron-triggered full refresh.
_running_sources: set[int] = set()
_running_lock = threading.Lock()


def _state(tenant):
    job = tenant.watchlist_refresh or {"status": "idle"}
    if job["status"] == "running" and time() - job["updated"] > 1800:
        return job | {"status": "interrupted"}
    return job


def _source_retry_state(tenant, source_id: int) -> dict:
    """Return the last single-store retry state for this source, or idle."""
    retries = (tenant.watchlist_refresh or {}).get("retries", {})
    job = retries.get(str(source_id), {"status": "idle"})
    if job["status"] == "running" and time() - job.get("updated", 0) > 900:
        return job | {"status": "interrupted"}
    return job


def _save_retry(tenant_id: int, source_id: int, retry_job: dict) -> bool:
    """Persist the per-source retry state inside Tenant.watchlist_refresh["retries"]."""
    with SessionLocal(tenant_id=tenant_id) as db:
        tenant = billing.lock_tenant(db, tenant_id)
        if not tenant:
            return False
        current = dict(tenant.watchlist_refresh or {"status": "idle"})
        retries = dict(current.get("retries") or {})
        if retries.get(str(source_id), {}).get("id") != retry_job["id"]:
            return False
        retries[str(source_id)] = retry_job | {"updated": time()}
        tenant.watchlist_refresh = current | {"retries": retries}
        db.commit()
        return True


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
    sources = db.execute(select(Source.id, Source.canonical_url).where(
        Source.id.in_(signals._watched(tenant_id)), Source.status == "active",
        Source.platform == "shopify").order_by(Source.id)).all()
    ids = [sid for sid, url in sources if policy.decision(url) != "hold"]
    if sources and not ids:
        raise HTTPException(422, "Collection paused pending permission for these stores.")
    if not ids:
        raise HTTPException(422, "Add an active Shopify store to your watchlist first.")
    if any(_source_retry_state(tenant, sid)["status"] == "running" for sid in ids):
        raise HTTPException(409, "Wait for the single-store retry to finish.")
    if not _capacity.acquire(blocking=False):
        raise HTTPException(503, "The collector is busy. Please try again in a few minutes.")
    try:
        job = dict(id=uuid4().hex, status="running", updated=time(), total=len(ids),
                   done=0, succeeded=0, products=0, incomplete=[])
        # Preserve any in-progress single-store retry states.
        existing_retries = (tenant.watchlist_refresh or {}).get("retries")
        tenant.watchlist_refresh = job | ({"retries": existing_retries} if existing_retries else {})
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
        # Preserve any single-store retry state that may coexist.
        existing = dict(tenant.watchlist_refresh or {})
        retries = existing.get("retries")
        updated = job | {"updated": time()}
        if retries:
            updated["retries"] = retries
        tenant.watchlist_refresh = updated
        db.commit()
        return True


def _run(tenant_id, ids, job):
    job = dict(job)
    with _running_lock:
        _running_sources.update(ids)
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
        if job["succeeded"]:
            report_cache.warm(tenant_id)
        if not job["succeeded"]:
            job["status"] = "failed"
        elif not derived.refresh() or job["incomplete"]:
            job["status"] = "partial"
    except Exception:
        log.exception("Manual refresh interrupted")
        job["status"] = "interrupted"
    finally:
        with _running_lock:
            _running_sources.difference_update(ids)
        try:
            _save(tenant_id, job)
        finally:
            _capacity.release()


# ── Single-store retry ────────────────────────────────────────────────────────

@router.get("/{source_id}")
def source_retry_status(source_id: int, tenant_id: int = Depends(current_tenant),
                        db: Session = Depends(get_db)):
    """Current state of the last single-store retry for this source."""
    _assert_watched(db, tenant_id, source_id)
    tenant = db.get(Tenant, tenant_id)
    job = _source_retry_state(tenant, source_id)
    run = db.scalar(select(SourceRun).where(SourceRun.source_id == source_id)
                    .order_by(SourceRun.observed_on.desc(), SourceRun.id.desc()))
    return {**job, "last_run": _run_summary(run)}


@router.post("/{source_id}", status_code=202)
def start_source_retry(source_id: int, tasks: BackgroundTasks,
                       tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    """Retry a single store without touching the other watched sources."""
    _assert_watched(db, tenant_id, source_id)
    tenant = billing.lock_tenant(db, tenant_id)

    if _state(tenant)["status"] == "running":
        raise HTTPException(503, "A watchlist refresh is already running.")
    previous = _source_retry_state(tenant, source_id)
    if previous["status"] == "running":
        return previous
    if time() - previous.get("updated", 0) < 60:
        raise HTTPException(429, "Please wait a minute between retries.")

    with _running_lock:
        if source_id in _running_sources:
            raise HTTPException(503, "This store is already being collected. Please try again shortly.")

    source = db.scalar(select(Source).where(
        Source.id == source_id, Source.status == "active", Source.platform == "shopify"))
    if not source:
        raise HTTPException(422, "This store cannot be retried (not active or not Shopify).")

    if policy.decision(source.canonical_url) == "hold":
        raise HTTPException(403, "Collection paused pending permission. Retrying cannot resolve this.")
    retry_job: dict = {
        "id": uuid4().hex, "source_id": source_id,
        "status": "running",
        "updated": time(),
        "products": 0,
        "error_kind": None,
    }
    # Save in the same transaction that holds the billing lock — avoids a second lock acquisition.
    current = dict(tenant.watchlist_refresh or {"status": "idle"})
    retries = dict(current.get("retries") or {})
    retries[str(source_id)] = retry_job
    tenant.watchlist_refresh = current | {"retries": retries}
    db.commit()
    tasks.add_task(_run_single, tenant_id, source_id, source.canonical_url, retry_job)
    return retry_job


def _run_single(tenant_id: int, source_id: int, canonical_url: str, retry_job: dict):
    retry_job = dict(retry_job)
    with _running_lock:
        _running_sources.add(source_id)
    try:
        result = scraper._collect({"url": canonical_url + "/products.json"})
        retry_job["products"] = result.get("items", 0)
        retry_job["pages"] = result.get("pages", 0)
        retry_job["error_kind"] = _classify_error(result.get("error") or "")
        if result["complete"]:
            retry_job["status"] = "success"
            enrich.categorize_new(source_id)
            report_cache.warm(tenant_id)
            derived.refresh()
        elif result.get("items", 0) > 0:
            retry_job["status"] = "partial"
        else:
            retry_job["status"] = "failed"
    except Exception as exc:
        log.exception("Single-store retry error for source %s", source_id)
        msg = scraper._describe(exc)
        retry_job["status"] = "failed"
        retry_job["error_kind"] = _classify_error(msg)
    finally:
        with _running_lock:
            _running_sources.discard(source_id)
        _save_retry(tenant_id, source_id, retry_job)


def _assert_watched(db: Session, tenant_id: int, source_id: int):
    """404 whether the source does not exist or the tenant does not watch it."""
    watched = db.scalar(
        select(WatchlistSource.source_id)
        .join(Watchlist, Watchlist.id == WatchlistSource.watchlist_id)
        .where(Watchlist.tenant_id == tenant_id, Watchlist.active.is_(True),
               WatchlistSource.source_id == source_id)
    )
    if watched is None:
        raise HTTPException(404, "Source not found.")


def _run_summary(run) -> dict | None:
    if run is None:
        return None
    from freshness import as_utc
    return {
        "observed_on": run.observed_on,
        "status": run.status,
        "complete": run.complete,
        "items_found": run.items_found,
        "pages_fetched": run.pages_fetched,
        "completed_at": as_utc(run.completed_at),
        "error_kind": _classify_error(run.error_message or ""),
    }


def _classify_error(message: str) -> str | None:
    """Bucket a raw error string into a stable category for the UI."""
    if not message:
        return None
    m = message.lower()
    if any(k in m for k in ("403", "forbidden", "access denied", "disallows")):
        return "access_denied"
    if "cap" in m or "25,000" in m or "max_pages" in m or "truncated" in m:
        return "partial_catalog"
    if any(k in m for k in ("429", "500", "502", "503", "504", "timeout", "connectionerror",
                             "connection", "unreachable", "refused")):
        return "transient"
    if "no products" in m or "empty" in m or "no public" in m:
        return "empty_feed"
    return "unknown"
