"""Tenant setup and competitor discovery."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import billing
import discovery
import watchlists
from auth import Profile, current_user
from db import get_db
from models import Preference, Source, Tenant, Watchlist, WatchlistSource
from scraper import register_source

router = APIRouter(prefix="/onboarding")


class Company(BaseModel):
    company: str = Field(min_length=1, max_length=120)


class Competitors(BaseModel):
    urls: list[HttpUrl] = Field(max_length=1000)  # the plan sets the real limit


class Categories(BaseModel):
    categories: list[str] = Field(min_length=1, max_length=3)


@router.get("")
def read_setup(user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    pref = db.scalar(select(Preference).filter_by(user_id=user.id))
    return {"company": tenant.company, "step": tenant.setup_step,
            "urls": pref.competitors if pref else [], "categories": pref.categories if pref else []}


@router.put("/company")
def company(body: Company, user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    if not body.company.strip():
        raise HTTPException(422, "Enter a company name.")
    tenant = db.get(Tenant, user.tenant_id)
    tenant.company = body.company.strip()
    tenant.setup_step = max(tenant.setup_step, 2)  # also edited from settings, after setup
    db.commit()
    return {"step": 2}


async def _validate_stores(urls):
    # Bound both outbound concurrency and the time spent on large submissions.
    results = {}
    try:
        async with asyncio.timeout(25):
            for start in range(0, len(urls), 5):
                batch = urls[start:start + 5]
                checks = await asyncio.gather(*(discovery.validate_url(url) for url in batch))
                results.update(zip(batch, checks))
    except TimeoutError:
        raise HTTPException(422, "Store checks timed out. Try fewer URLs at once.") from None
    return results


@router.put("/competitors")
def competitors(body: Competitors, user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    try:
        urls = list(dict.fromkeys(discovery.store_url(str(url)) for url in body.urls))
    except ValueError:
        raise HTTPException(422, "Enter public store URLs without credentials or custom ports.") from None

    # Reject requests that cannot fit before doing network I/O. Recheck actual
    # usage under the tenant lock below, including separately added stores.
    billing.check_limit(db.get(Tenant, user.tenant_id), "sources",
                        billing.usage(db, user.tenant_id)["sources"], len(urls))
    known = set(db.scalars(select(Source.canonical_url).where(Source.canonical_url.in_(urls))))
    missing = [url for url in urls if url not in known]
    checked = {}
    if missing:
        db.rollback()  # release the connection before contacting stores
        checked = asyncio.run(_validate_stores(missing))
        errors = [f"{url}: {watchlists.REFUSALS.get(result['reason'], watchlists.UNREACHABLE)}"
                  for url, result in checked.items() if not result["trackable"]]
        if errors:
            raise HTTPException(422, " ".join(errors))

    tenant = billing.lock_tenant(db, user.tenant_id)
    before = billing.usage(db, tenant.id)["sources"]
    for url in sorted(checked):
        register_source(db, url, checked[url]["currency"])
    sources = {s.canonical_url: s.id for s in db.scalars(select(Source).where(
        Source.canonical_url.in_(urls), Source.status == "active", Source.platform == "shopify"))}
    unavailable = [url for url in urls if url not in sources]
    if unavailable:
        raise HTTPException(422, "Tracking is unavailable for: " + ", ".join(unavailable))
    watch = db.scalar(select(Watchlist).filter_by(active=True).order_by(Watchlist.id))
    if not watch and urls:
        watch = Watchlist()
        db.add(watch)
        db.flush()
    pref = db.scalar(select(Preference).filter_by(user_id=user.id))
    if not pref:
        pref = Preference(user_id=user.id)
        db.add(pref)
    if watch:
        # Preserve sources added independently of setup.
        previous = select(Source.id).where(Source.canonical_url.in_(pref.competitors or []))
        db.execute(delete(WatchlistSource).where(
            WatchlistSource.watchlist_id == watch.id, WatchlistSource.source_id.in_(previous)))
        existing = set(db.scalars(select(WatchlistSource.source_id).filter_by(watchlist_id=watch.id)))
        db.add_all(WatchlistSource(watchlist_id=watch.id, source_id=sid)
                   for sid in sources.values() if sid not in existing)
        db.flush()
        billing.enforce_limit(db, tenant, "sources", before)
    pref.competitors = urls
    tenant.setup_step = 3
    db.commit()
    return {"step": 3, "urls": urls}


@router.put("/categories")
def categories(body: Categories, user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    pref = db.scalar(select(Preference).filter_by(user_id=user.id))
    if not pref:
        raise HTTPException(422, "Save your competitors first.")
    if any(not c.strip() or len(c) > 120 for c in body.categories):
        raise HTTPException(422, "Choose valid categories.")
    pref.categories = list(dict.fromkeys(body.categories))
    db.get(Tenant, user.tenant_id).setup_step = 4
    db.commit()
    return {"step": 4}


@router.put("/complete")
def complete(user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    if tenant.setup_step != 4 or not tenant.company:
        raise HTTPException(422, "Complete the previous steps first.")
    tenant.setup_step = 5
    db.commit()
    return {"step": 5}
