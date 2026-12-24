"""Watchlist management. Sources are shared market data; which ones a tenant watches is private."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import billing
import discovery
import collection_policy as policy
import scraper
import signals
from auth import current_tenant
from db import get_db
from freshness import as_utc, is_overdue
from models import Preference, Source, SourceRun, Watchlist, WatchlistSource

router = APIRouter()
UNREACHABLE = "We couldn’t reach this store. Check the URL or try again later."
REFUSALS = {  # discovery.validate_url reasons, for customers
    policy.PENDING: "Collection paused pending permission. An authorized feed is required.",
    "not supported": "We couldn’t find a Shopify product feed here. We only support Shopify stores. "
                     "If this is one, enter the address its home page opens at.",
    "robots.txt disallows the product feed": "This store doesn’t allow automated tracking.",
    "access denied": "This store blocks automated tracking.",
    "no public products": "This store has no public products to track.",
}


class WatchlistIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class SourceIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


def _health(db: Session, source_ids) -> dict[int, dict]:
    """Collection health by source ID, with failure kind for the UI."""
    from manual_refresh import _classify_error
    runs = select(SourceRun).where(SourceRun.source_id.in_(source_ids))
    newest = (select(SourceRun.source_id, func.max(SourceRun.observed_on).label("day"))
              .group_by(SourceRun.source_id).subquery())
    latest = {r.source_id: r for r in db.scalars(runs.join(
        newest, (newest.c.source_id == SourceRun.source_id) & (newest.c.day == SourceRun.observed_on)))}
    out = {}
    for source in db.scalars(select(Source).where(Source.id.in_(source_ids))):
        run, last_success = latest.get(source.id), as_utc(source.last_success)
        last_run = None
        if run:
            error_msg = run.error_message or ""
            last_run = {
                "observed_on": run.observed_on,
                "status": run.status,
                "complete": run.complete,
                "completed_at": as_utc(run.completed_at),
                "items_found": run.items_found,
                "pages_fetched": run.pages_fetched,
                "error_kind": _classify_error(error_msg),
            }
        out[source.id] = {
            "collection_policy": policy.decision(source.canonical_url),
            "id": source.id, "url": source.canonical_url, "platform": source.platform, "status": source.status,
            "last_success": last_success,
            "overdue": source.status == "active" and is_overdue(last_success, source.created_at),
            "consecutive_failures": source.consecutive_failures,
            "blocked_since": as_utc(source.blocked_since),
            "last_run": last_run,
        }
    return out


def _watchlist(db: Session, watchlist_id: int) -> Watchlist:
    watch = db.scalar(select(Watchlist).filter_by(id=watchlist_id))  # tenant-scoped by the session
    if not watch:
        raise HTTPException(404, "Watchlist not found.")
    return watch


@router.get("/watchlists")
def watchlists(tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    links = db.execute(select(WatchlistSource.watchlist_id, WatchlistSource.source_id)
                       .join(Watchlist, Watchlist.id == WatchlistSource.watchlist_id)
                       .where(Watchlist.tenant_id == tenant_id)).all()
    health = _health(db, {source_id for _, source_id in links})
    return [{"id": w.id, "name": w.name, "active": w.active,
             "sources": sorted((health[sid] for wid, sid in links if wid == w.id), key=lambda s: s["url"])}
            for w in db.scalars(select(Watchlist).order_by(Watchlist.id))]


@router.post("/watchlists", status_code=201)
def create_watchlist(body: WatchlistIn, db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Enter a watchlist name.")
    watch = Watchlist(name=name, active=True)
    db.add(watch)
    db.commit()
    return {"id": watch.id, "name": watch.name, "active": watch.active, "sources": []}


@router.post("/watchlists/{watchlist_id}/sources", status_code=201)
def add_source(watchlist_id: int, body: SourceIn, tenant_id: int = Depends(current_tenant),
               db: Session = Depends(get_db)):
    """422 explains why a store cannot be tracked. New stores join the next daily collection."""
    _watchlist(db, watchlist_id)
    try:
        url = discovery.store_url(body.url)
    except ValueError:
        raise HTTPException(422, "Enter a valid store URL, such as https://store.com.") from None
    source = db.scalar(select(Source).filter_by(canonical_url=url))
    checked = None
    if source is None:
        db.rollback()  # give the connection back while waiting for the store
        checked = asyncio.run(discovery.validate_url(url))
        if not checked["trackable"]:
            raise HTTPException(422, REFUSALS.get(checked["reason"], UNREACHABLE))
    elif source.status != "active" or source.platform != "shopify":
        raise HTTPException(422, "This store can’t be tracked.")

    tenant = billing.lock_tenant(db, tenant_id)
    _watchlist(db, watchlist_id)
    before = billing.usage(db, tenant_id)["sources"]
    # Same transaction as the limit, so a refused request never adds a store to collection.
    source_id = source.id if source else scraper.register_source(db, url, checked["currency"])
    if db.get(WatchlistSource, (watchlist_id, source_id)):
        raise HTTPException(409, "This store is already on the watchlist.")
    db.add(WatchlistSource(watchlist_id=watchlist_id, source_id=source_id))
    db.flush()
    billing.enforce_limit(db, tenant, "sources", before)
    db.commit()
    return _health(db, [source_id])[source_id]


@router.delete("/watchlists/{watchlist_id}/sources/{source_id}")
def remove_source(watchlist_id: int, source_id: int, tenant_id: int = Depends(current_tenant),
                  db: Session = Depends(get_db)):
    """Stops watching. The store's shared history stays."""
    _watchlist(db, watchlist_id)
    link = db.get(WatchlistSource, (watchlist_id, source_id))
    if not link:
        raise HTTPException(404, "This store is not on the watchlist.")
    db.delete(link)
    db.flush()
    # Setup remembers its stores and would add this one back when saved again.
    if not db.scalar(signals._watched(tenant_id).where(WatchlistSource.source_id == source_id)):
        url = db.get(Source, source_id).canonical_url
        for pref in db.scalars(select(Preference)):
            if url in (pref.competitors or []):
                pref.competitors = [u for u in pref.competitors if u != url]
    db.commit()
    return {"ok": True}


@router.get("/sources/{source_id}/status")
def source_status(source_id: int, tenant_id: int = Depends(current_tenant), db: Session = Depends(get_db)):
    watched = db.scalar(select(WatchlistSource.source_id).join(Watchlist, Watchlist.id == WatchlistSource.watchlist_id)
                        .where(Watchlist.tenant_id == tenant_id, WatchlistSource.source_id == source_id))
    if watched is None:  # the same answer whether it does not exist or is not watched
        raise HTTPException(404, "Source not found.")
    return _health(db, [source_id])[source_id]
