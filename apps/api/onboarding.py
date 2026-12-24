"""Tenant setup. Only registered collection sources can enter a watchlist."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import billing
from auth import Profile, current_user
from db import get_db
from models import Preference, Source, Tenant, Watchlist, WatchlistSource
from scraper import canonical_url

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


@router.put("/competitors")
def competitors(body: Competitors, user: Profile = Depends(current_user), db: Session = Depends(get_db)):
    # Match the collector's canonical identity without issuing requests to arbitrary hosts.
    if any(url.username or url.password for url in body.urls):
        raise HTTPException(422, "Remove credentials from the URLs.")
    urls = list(dict.fromkeys(canonical_url(str(url)) for url in body.urls))
    sources = {s.canonical_url: s.id for s in db.scalars(select(Source).where(
        Source.canonical_url.in_(urls), Source.status == "active", Source.platform == "shopify"))}
    missing = [url for url in urls if url not in sources]
    if missing:
        raise HTTPException(422, "We can’t track these stores yet: " + ", ".join(missing))

    tenant = billing.lock_tenant(db, user.tenant_id)
    before = billing.usage(db, tenant.id)["sources"]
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
