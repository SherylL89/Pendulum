import base64
import logging
import os
from time import perf_counter
from datetime import date, timedelta
from typing import Literal

import jwt
from fastapi.responses import HTMLResponse
from fastapi import Depends, FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

import ai
import analytics
import assortment
import attribute_markdowns
import campaigns
import auth
import billing
import calibration
import benchmark
import catalog
import onboarding
import discovery
import digest
import digest_email
import embeddings
import enrich
import newsletter_ingest
import manual_refresh
import fashion_matching
import markdown_intelligence
import pdf_export
import planning
import reports
import report_cache
import scraper
import shopify_oauth
import signals
import team
import watchlists
from db import SessionLocal, engine, get_db
from freshness import source_freshness
from models import (
    Collection, LegacyProduct, Newsletter, Preference, PricePoint, ProductV2, Review, TrendReport, User, Variant,
)


def _startup():
    """Alembic owns the application schema. Vector storage is optional."""
    try:
        embeddings.ensure_schema()
    except Exception as e:
        print(f"WARNING: startup step 'vector schema' failed: {e}")


_startup()

app = FastAPI(title="Pendulum API", version="0.2.0")

app.include_router(auth.router)
app.include_router(assortment.router)
app.include_router(attribute_markdowns.router)
app.include_router(campaigns.router)
app.include_router(shopify_oauth.router)
app.include_router(calibration.router)
app.include_router(signals.router)
app.include_router(benchmark.router)
app.include_router(onboarding.router)
app.include_router(team.router)
app.include_router(manual_refresh.router)
app.include_router(fashion_matching.router)
app.include_router(markdown_intelligence.router)
app.include_router(watchlists.router)
app.include_router(discovery.router)
app.include_router(billing.router)
app.include_router(reports.router)
app.include_router(planning.router)
app.middleware("http")(auth.require_session)
app.add_exception_handler(RequestValidationError, auth.validation_error)


@app.middleware("http")
async def report_timing(request, call_next):
    path = request.url.path
    if path not in {"/assortment", "/assortment/summary", "/markdowns", "/markdowns/summary",
                    "/markdowns/products", "/attribute-markdowns", "/attribute-markdowns/products"}:
        return await call_next(request)
    start = perf_counter()
    response = await call_next(request)
    elapsed = (perf_counter() - start) * 1000
    response.headers["Server-Timing"] = f"app;dur={elapsed:.1f}"
    response.headers["Cache-Control"] = "private, no-store"
    logging.getLogger("uvicorn.error").info(
        "report_request path=%s status=%s ms=%.1f cache=%s", path, response.status_code,
        elapsed, response.headers.get("X-Report-Cache", "bypass"))
    return response


app.add_middleware(
    CORSMiddleware, allow_origins=auth.allowed_origins(), allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"], expose_headers=["Authorization", "Server-Timing", "X-Report-Cache"],
)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/health/freshness")
def health_freshness(db: Session = Depends(get_db)):
    return source_freshness(db)


@app.get("/health/db")
def health_db():
    try:
        with engine.connect() as conn:
            conn.execute(select(1))
    except Exception:
        raise HTTPException(503, "Database unavailable") from None
    return {"connected": True}


# ---------- dashboard ----------
# Lists cover the sources on the tenant's watchlists, like /signals. A product ID works
# regardless, because market data is shared and collections outlive watchlist changes.

@app.get("/dashboard")
def dashboard(days: int = Query(catalog.CHANGE_DAYS, ge=1, le=366), db: Session = Depends(get_db),
              user: auth.Profile = Depends(auth.current_user)):
    """The latest complete collection, compared with the first one up to `days` earlier."""
    pref = db.scalar(select(Preference).filter_by(user_id=user.id))
    watched = signals._watched(user.tenant_id)
    listing = catalog.Listing(db, watched, days)
    facts, period = listing.facts.c, listing.period
    total, eligible, covered, comparable, on_sale = db.execute(select(
        func.count(facts.product_id), func.count(facts.price), func.count(facts.discount_pct), func.count(facts.price_then),
        func.coalesce(func.sum(case((facts.discount_pct > 0, 1), else_=0)), 0))
        .select_from(listing.facts)).one()
    change = func.abs(1.0 * facts.price_now / facts.price_then - 1)
    movers = listing.query.where(facts.price_now != facts.price_then).order_by(change.desc(), ProductV2.id).limit(8)
    categories = analytics.category_trends(db, listing)
    new = [c["new"] for c in categories if c["new"] is not None]
    return {
        "preference": {
            "categories": pref.categories if pref else [],
            "competitors": pref.competitors if pref else [],
        },
        "tracking": {**signals._tracking(db, watched), **period.coverage, "observed_on": period.observed_on, "since": period.since},
        # new_items is null until there are two complete collections to compare
        "stats": {"all_items": total, "new_items": sum(new) if new else None, "sale_items": on_sale},
        "pricing": {"eligible": eligible, "missing_compare": eligible - covered, "comparable": comparable},
        "movers": listing.cards(movers),
        "categories": categories,
    }


# ---------- products / performance ----------

@app.get("/products")
def products(
    category: str | None = None,
    brand: str | None = None,
    color: str | None = None,
    material: str | None = None,
    all_listings: bool = False,
    price_min: float | None = None,
    price_max: float | None = None,
    sort: Literal["demand", "newest", "markdown"] = "demand",
    limit: int = Query(60, ge=1, le=100),
    offset: int = Query(0, ge=0),
    tenant_id: int = Depends(auth.current_tenant),
    db: Session = Depends(get_db),
):
    listing = catalog.Listing(db, signals._watched(tenant_id))
    facts = listing.facts.c
    q = listing.query if all_listings else listing.query.where(facts.price.is_not(None))
    if category:
        q = q.where(signals.CATEGORY == category)
    if brand:
        q = q.where(ProductV2.vendor == brand)
    if color:
        q = q.where(or_(ProductV2.normalized_color.icontains(color, autoescape=True), ProductV2.id.in_(
            select(Variant.product_id).where(Variant.color.icontains(color, autoescape=True)))))
    if material:
        q = q.where(ProductV2.normalized_material.icontains(material, autoescape=True))
    if price_min is not None:
        q = q.where(facts.price >= price_min)
    if price_max is not None:
        q = q.where(facts.price <= price_max)
    order = {
        "demand": listing.by_demand,
        "newest": (ProductV2.published_at.desc().nulls_last(), ProductV2.id),
        "markdown": (facts.discount_pct.desc().nullslast(), ProductV2.id),
    }[sort]

    def options(expression):
        return list(db.scalars(select(expression).join(listing.facts, facts.product_id == ProductV2.id)
                               .where(expression.is_not(None)).distinct().order_by(expression)))

    return {
        "tracking": signals._tracking(db, signals._watched(tenant_id)),
        "total": db.scalar(select(func.count()).select_from(q.with_only_columns(ProductV2.id).subquery())),
        "categories": options(signals.CATEGORY), "brands": options(ProductV2.vendor),
        "items": listing.cards(q.order_by(*order).limit(limit).offset(offset)),
    }


@app.get("/products/compare")
def compare(ids: str, db: Session = Depends(get_db)):
    cards = catalog.by_ids(db, _int_ids(ids.split(","))[:6])
    for card in cards:
        if card["exclusion"]:
            card.update(price=None, price_max=None, discount_pct=None)
    return cards


def _int_ids(values) -> list[int]:
    return list(dict.fromkeys(int(x) for x in values if x.strip().isdecimal() and int(x) < 2**31))


@app.get("/products/{pid}")
def product_detail(pid: int, date_from: date | None = None, db: Session = Depends(get_db)):
    found = catalog.by_ids(db, [pid])
    if not found:
        raise HTTPException(404)
    return {**found[0], "variant_list": catalog.variants(db, pid), "history": catalog.history(db, pid, date_from)}


def _closest(db: Session, tenant_id: int, text: str, category: str | None, exclude: int | None = None) -> list[dict]:
    """Nine watched products by embedding, or from the same category when none are embedded."""
    ids = embeddings.search(embeddings.embed_text(text), limit=100, exclude_id=exclude)
    listing = catalog.Listing(db, signals._watched(tenant_id))
    found = {c["id"]: c for c in listing.cards(listing.query.where(ProductV2.id.in_(ids)))} if ids else {}
    if found:
        return [found[i] for i in ids if i in found][:9]
    if not category:
        return []
    return listing.cards(listing.query.where(ProductV2.normalized_category == category, ProductV2.id != (exclude or 0))
                         .order_by(*listing.by_demand).limit(9))


@app.get("/products/{pid}/similar")
def similar(pid: int, tenant_id: int = Depends(auth.current_tenant), db: Session = Depends(get_db)):
    """Vector similarity via pgvector (or brute-force cosine in dev)."""
    p = db.get(ProductV2, pid)
    if not p:
        raise HTTPException(404)
    return _closest(db, tenant_id, embeddings.product_text(p), p.normalized_category, exclude=pid)


@app.post("/find-similar")
async def find_similar(file: UploadFile = File(...), tenant_id: int = Depends(auth.current_tenant),
                       db: Session = Depends(get_db)):
    data = await file.read()
    tags = ai.tag_image(base64.b64encode(data).decode(), file.content_type or "image/png")
    text = " ".join([
        str(tags.get("category", "")), str(tags.get("style", "")), str(tags.get("material", "")),
        " ".join(tags.get("colors", []) if isinstance(tags.get("colors"), list) else []),
    ])
    # The tags are free text; bring them to the vocabulary products are normalized to.
    category = enrich._match(f"{tags.get('category', '')} {tags.get('style', '')}", enrich.CATEGORY_WORDS)
    return {"tags": tags, "matches": _closest(db, tenant_id, text, category)}


# ---------- collections ----------

class CollectionIn(BaseModel):
    name: str


class CollectIn(BaseModel):
    product_id: int


@app.get("/collections")
def collections(db: Session = Depends(get_db)):
    out = []
    for c in db.scalars(select(Collection)).all():
        out.append({"id": c.id, "name": c.name, "count": len(c.product_ids or []),
                    "shared_with": c.shared_with, "products": catalog.by_ids(db, (c.product_ids or [])[:6])})
    return out


@app.post("/collections")
def create_collection(body: CollectionIn, user: auth.Profile = Depends(auth.current_user),
                      db: Session = Depends(get_db)):
    c = Collection(name=body.name, owner_id=user.id, product_ids=[])
    db.add(c)
    db.commit()
    return {"id": c.id, "name": c.name}


@app.post("/collections/{cid}/collect")
def collect(cid: int, body: CollectIn, db: Session = Depends(get_db)):
    c = db.get(Collection, cid)
    if not c or not db.get(ProductV2, body.product_id):
        raise HTTPException(404)
    ids = list(c.product_ids or [])
    if body.product_id not in ids:
        ids.append(body.product_id)
    c.product_ids = ids
    db.commit()
    return {"ok": True, "count": len(ids)}


class ShareIn(BaseModel):
    user_ids: list[int]


@app.post("/collections/{cid}/share")
def share_collection(cid: int, body: ShareIn, db: Session = Depends(get_db)):
    c = db.get(Collection, cid)
    if not c:
        raise HTTPException(404)
    valid = {u.id for u in db.scalars(select(User)).all()}
    c.shared_with = [u for u in body.user_ids if u in valid]
    db.commit()
    return {"ok": True, "shared_with": c.shared_with}


class RenameIn(BaseModel):
    name: str


@app.post("/collections/{cid}/rename")
def rename_collection(cid: int, body: RenameIn, db: Session = Depends(get_db)):
    c = db.get(Collection, cid)
    if not c:
        raise HTTPException(404)
    c.name = body.name[:120]
    db.commit()
    return {"ok": True, "name": c.name}


# ---------- newsletters ----------

def _newsletter(n: Newsletter):
    return {"id": n.id, "brand": n.brand, "subject": n.subject, "kind": n.kind,
            "received_at": n.received_at.isoformat(), "read": bool(n.read)}


@app.get("/newsletters")
def newsletters(brand: str | None = None, kind: str | None = None, search: str = "",
                start: date | None = None, end: date | None = None,
                offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    q = select(Newsletter).order_by(Newsletter.received_at.desc(), Newsletter.id.desc())
    if brand:
        q = q.where(Newsletter.brand == brand)
    if kind:
        q = q.where(Newsletter.kind == kind)
    if search.strip():
        q = q.where(or_(Newsletter.subject.icontains(search.strip(), autoescape=True),
                        Newsletter.body.icontains(search.strip(), autoescape=True)))
    if start:
        q = q.where(Newsletter.received_at >= start)
    if end and end < date.max:
        q = q.where(Newsletter.received_at < end + timedelta(days=1))
    rows = db.scalars(q.offset(offset).limit(61)).all()
    brands = db.scalars(select(Newsletter.brand).distinct().order_by(Newsletter.brand)).all()
    return {"brands": brands, "kinds": newsletter_ingest.KINDS, "has_more": len(rows) > 60,
            "items": [_newsletter(n) for n in rows[:60]]}


@app.get("/newsletters/unread-count")
def unread_count(db: Session = Depends(get_db)):
    return {"count": db.scalar(select(func.count(Newsletter.id)).where(Newsletter.read == 0)) or 0}


@app.get("/newsletters/{nid}")
def newsletter_detail(nid: int, db: Session = Depends(get_db)):
    n = db.get(Newsletter, nid)
    if not n:
        raise HTTPException(404)
    return {**_newsletter(n), "body": n.body}


@app.post("/newsletters/{nid}/read")
def mark_read(nid: int, db: Session = Depends(get_db)):
    n = db.get(Newsletter, nid)
    if not n:
        raise HTTPException(404)
    n.read = 1
    db.commit()
    return {"ok": True}


class NewsletterIn(BaseModel):
    subject: str
    body: str = ""
    brand: str | None = None
    message_id: str | None = None


@app.post("/newsletters/ingest")
def ingest_newsletter(item: NewsletterIn, tenant_id: int = Depends(auth.current_tenant)):
    """Authenticated manual intake. Use a stable message_id for retryable delivery."""
    try:
        nid = newsletter_ingest.ingest_one(item.brand, item.subject, item.body,
                                            tenant_id=tenant_id, message_id=item.message_id)
    except newsletter_ingest.InboxError as error:
        raise HTTPException(error.status, str(error)) from None
    return {"id": nid}


@app.get("/newsletters/inbox/status")
def inbox_status(admin: auth.Profile = Depends(auth.require_admin)):
    return newsletter_ingest.inbox_status(admin.tenant_id)


@app.post("/newsletters/inbox/test")
def test_inbox(admin: auth.Profile = Depends(auth.require_admin)):
    try:
        return newsletter_ingest.test_inbox(admin.tenant_id)
    except newsletter_ingest.InboxError as error:
        raise HTTPException(error.status, str(error)) from None


@app.post("/newsletters/poll")
def poll_inbox(admin: auth.Profile = Depends(auth.require_admin)):
    try:
        return newsletter_ingest.poll_report(admin.tenant_id)
    except newsletter_ingest.InboxError as error:
        raise HTTPException(error.status, str(error)) from None


@app.get("/newsletters/{nid}/pdf")
def newsletter_pdf(nid: int, db: Session = Depends(get_db)):
    n = db.get(Newsletter, nid)
    if not n:
        raise HTTPException(404)
    data = pdf_export.render_pdf(n.subject, f"{n.brand} · {n.kind} · {n.received_at:%Y-%m-%d}", n.body or "(no body)")
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="newsletter-{nid}.pdf"'})


# ---------- trends ----------

@app.get("/trends")
def trends(db: Session = Depends(get_db)):
    rows = db.scalars(select(TrendReport).order_by(TrendReport.created_at.desc())).all()
    return [
        {"id": t.id, "title": t.title, "kind": t.kind, "season": t.season,
         "summary": t.summary, "body": t.body} for t in rows
    ]


@app.get("/trends/{tid}/pdf")
def trend_pdf(tid: int, db: Session = Depends(get_db)):
    t = db.get(TrendReport, tid)
    if not t:
        raise HTTPException(404)
    data = pdf_export.render_pdf(t.title, f"{t.season} · {t.kind}", t.summary + "\n\n" + (t.body or ""))
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="trend-{tid}.pdf"'})


@app.post("/admin/snapshot")
def admin_snapshot():
    """Manually trigger an ingestion run (also scheduled by external cron)."""
    result = scraper.snapshot()
    if result["items"]:
        report_cache.warm()
    return result


@app.post("/admin/backfill-embeddings")
def admin_backfill():
    """Embed all products — run once after pointing VECTOR_DATABASE_URL at Supabase."""
    return {"embedded": embeddings.backfill()}


@app.get("/dashboard/analytics")
def dashboard_analytics(category: str | None = None, tenant_id: int = Depends(auth.current_tenant),
                        db: Session = Depends(get_db)):
    """Market-level metrics powering the dashboard widgets."""
    return analytics.build(db, signals._watched(tenant_id), category)


@app.post("/admin/enrich")
def admin_enrich(limit: int = 300, use_vision: bool = False, force: bool = False, changed: bool = False):
    """Normalize v2 products by hand; the scheduled run is enrich.run() after collection.

    changed=true also redoes Claude results whose inputs have changed since; force=true
    redoes everything (after a logic change).
    """
    return enrich.run(limit=limit, use_vision=use_vision, force=force, changed=changed)


@app.post("/admin/purge-demo")
def purge_demo(db: Session = Depends(get_db)):
    """Remove seeded demo products (and their history/reviews) from the v1 tables, which no
    screen reads any more. Real scraped v1 products are kept."""
    demo = db.scalars(select(LegacyProduct)).all()
    demo = [p for p in demo if (p.attrs or {}).get("size") == "13cm*13cm*4cm"]  # seed marker
    ids = [p.id for p in demo]
    if ids:
        db.query(PricePoint).filter(PricePoint.product_id.in_(ids)).delete(synchronize_session=False)
        db.query(Review).filter(Review.product_id.in_(ids)).delete(synchronize_session=False)
        for p in demo:
            db.delete(p)
        db.commit()
    remaining = db.scalar(select(func.count(LegacyProduct.id)))
    return {"purged": len(ids), "remaining_products": remaining}


# ---------- digests ----------

@app.get("/digest/preview")
def preview_digest(cadence: digest.Cadence = "weekly", db: Session = Depends(get_db),
                   tenant_id: int = Depends(auth.current_tenant)):
    return digest.generate(db, tenant_id, cadence)


@app.post("/digest/send-test")
def send_test_digest(cadence: digest.Cadence = "weekly", db: Session = Depends(get_db),
                     user: auth.Profile = Depends(auth.current_user)):
    report = digest.generate(db, user.tenant_id, cadence)
    try:
        digest_email.send(report, user.tenant_id, user.id, user.email)
    except (KeyError, ValueError, OSError):
        raise HTTPException(503, "Digest delivery unavailable") from None
    return {"sent": True}


@app.get("/digest/unsubscribe", response_class=HTMLResponse)
def confirm_unsubscribe(token: str):
    # Mail scanners may follow GET links. Require a deliberate POST to opt out.
    return HTMLResponse('<form method="post"><button>Unsubscribe from Pendulum digests</button></form>',
                        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


@app.post("/digest/unsubscribe", response_class=HTMLResponse)
def unsubscribe(token: str):
    try:
        claims = jwt.decode(token, auth.signing_key(), algorithms=["HS256"], audience="unsubscribe",
                            options={"require": ["tid", "uid"]})
    except jwt.InvalidTokenError:
        raise HTTPException(400, "Invalid unsubscribe link") from None
    with SessionLocal(tenant_id=claims["tid"]) as db:
        user = db.get(User, claims["uid"])
        if user:
            user.digest_unsubscribed = True
            db.commit()
    return "You have unsubscribed from Pendulum digests."
