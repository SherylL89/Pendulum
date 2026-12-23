"""Watchlist management. Sources are shared market data; which ones a tenant watches is private."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl, TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import scraper
import signals
from auth import current_tenant
from db import get_db
from freshness import as_utc, is_overdue
from models import Preference, Source, SourceRun, Watchlist, WatchlistSource

router = APIRouter()


class WatchlistIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class SourceIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


def _health(db: Session, source_ids) -> dict[int, dict]:
    """Collection health by source ID."""
    runs = select(SourceRun).where(SourceRun.source_id.in_(source_ids))
    newest = (select(SourceRun.source_id, func.max(SourceRun.observed_on).label("day"))
              .group_by(SourceRun.source_id).subquery())
    latest = {r.source_id: r for r in db.scalars(runs.join(
        newest, (newest.c.source_id == SourceRun.source_id) & (newest.c.day == SourceRun.observed_on)))}
    succeeded = dict(db.execute(
        select(SourceRun.source_id, func.max(SourceRun.completed_at))
        .where(SourceRun.source_id.in_(source_ids), SourceRun.complete).group_by(SourceRun.source_id)).all())
    out = {}
    for source in db.scalars(select(Source).where(Source.id.in_(source_ids))):
        run, last_success = latest.get(source.id), as_utc(succeeded.get(source.id))
        out[source.id] = {
            "id": source.id, "url": source.canonical_url, "platform": source.platform, "status": source.status,
            "last_success": last_success,
            "overdue": source.status == "active" and is_overdue(last_success, source.created_at),
            "last_run": run and {"observed_on": run.observed_on, "status": run.status,
                                 "completed_at": as_utc(run.completed_at), "items_found": run.items_found},
        }
    return out


def _store_url(raw: str) -> str:
    raw = raw.strip()
    try:
        url = TypeAdapter(HttpUrl).validate_python(raw if "://" in raw else f"https://{raw}")
    except ValidationError:
        raise HTTPException(422, "Enter a valid store URL, such as https://store.com.") from None
    if url.username or url.password:
        raise HTTPException(422, "Remove credentials from the URL.")
    if url.port not in (80, 443):
        raise HTTPException(422, "Remove the port number from the URL.")
    return scraper.canonical_url(f"https://{url.host}{url.path or ''}")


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
def add_source(watchlist_id: int, body: SourceIn, db: Session = Depends(get_db)):
    """422 explains why a store cannot be tracked. New stores join the next daily collection."""
    _watchlist(db, watchlist_id)
    url = _store_url(body.url)
    source = db.scalar(select(Source).filter_by(canonical_url=url))
    if source is None:
        db.rollback()  # give the connection back while waiting for the store
        reason, currency = scraper.probe(url)
        if reason:
            raise HTTPException(422, reason)
        try:
            scraper._ensure_source({"url": f"{url}/products.json", "currency": currency})
        except IntegrityError:
            pass  # someone else registered it meanwhile
        source = db.scalar(select(Source).filter_by(canonical_url=url))
    if source.status != "active" or source.platform != "shopify":
        raise HTTPException(422, "This store can’t be tracked.")
    source_id = source.id
    if db.get(WatchlistSource, (watchlist_id, source_id)):
        raise HTTPException(409, "This store is already on the watchlist.")
    db.add(WatchlistSource(watchlist_id=watchlist_id, source_id=source_id))
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, "This store is already on the watchlist.") from None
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
