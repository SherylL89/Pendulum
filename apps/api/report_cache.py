"""Small, tenant-owned read models. Collection records remain authoritative."""
import logging
from time import perf_counter

from fastapi.encoders import jsonable_encoder
from sqlalchemy import and_, case, func, select, text, update

from db import SessionLocal
from freshness import as_utc
from models import ProductV2 as Product, Source, SourceRun as Run, Tenant, Variant, VariantSnapshot as Snap
from pricing import CURRENCIES, fresh_since, market
from signals import _watched

log = logging.getLogger("uvicorn.error")


def _panel(db, tenant_id):
    """Check membership, refreshed runs, categorization and price expiry in one trip."""
    watched = _watched(tenant_id)
    runs = (select(Run.source_id, func.max(Run.observed_on).label("latest"),
                   func.count().label("dates"), func.max(Run.completed_at).label("changed"))
            .where(Run.source_id.in_(watched), Run.complete, Run.status == "success")
            .group_by(Run.source_id).subquery())
    meta = (select(Product.source_id, func.max(Product.last_seen_at).label("seen"),
                   func.count(Product.normalized_category).label("classified"),
                   func.sum(Product.enrichment_version).label("version"))
            .where(Product.source_id.in_(watched)).group_by(Product.source_id).subquery())
    rows = db.execute(
        select(Source.id, Source.canonical_url, Source.currency, Run.id.label("rid"),
               runs.c.latest, runs.c.dates, runs.c.changed, Run.completed_at, Run.items_found,
               meta.c.seen, meta.c.classified, meta.c.version)
        .outerjoin(runs, runs.c.source_id == Source.id)
        .outerjoin(Run, and_(Run.source_id == Source.id, Run.observed_on == runs.c.latest))
        .outerjoin(meta, meta.c.source_id == Source.id)
        .where(Source.id.in_(watched)).order_by(Source.id)
    ).all()
    cutoff = fresh_since()
    stale = [r.id for r in rows if r.latest and (not r.completed_at or as_utc(r.completed_at) < cutoff)]
    fresh = [r.id for r in rows if r.latest and r.id not in stale and r.currency in CURRENCIES]
    key = jsonable_encoder([1, tenant_id, stale, fresh, [[*r, market(r.canonical_url)] for r in rows]])
    return key, rows, fresh


def _counts(db, rows, fresh):
    # Assortment uses a common date. Markdown uses each store's latest complete date.
    latest = max((r.latest for r in rows if r.latest), default=None)
    runs = [r.rid for r in rows if r.rid]
    styles = variants = categories = eligible = discounted = covered = listings = 0
    if runs:
        valid = and_(Product.source_id.in_(fresh), Snap.available, Snap.price > 0)
        def any_offer(condition):
            return func.max(case((condition, 1), else_=0))
        products = (select(Product.id, Product.normalized_category.label("category"),
                           Snap.observed_on.label("day"), func.count().label("variants"),
                           any_offer(valid).label("eligible"),
                           any_offer(and_(valid, Snap.compare_at_price > 0)).label("covered"),
                           any_offer(and_(valid, Snap.compare_at_price > Snap.price)).label("sale"))
                    .select_from(Snap).join(Variant, Variant.id == Snap.variant_id)
                    .join(Product, Product.id == Variant.product_id)
                    .join(Run, and_(Run.id == Snap.run_id, Run.source_id == Product.source_id,
                                    Run.observed_on == Snap.observed_on))
                    .where(Snap.run_id.in_(runs), Run.complete)
                    .group_by(Product.id, Product.normalized_category, Snap.observed_on).subquery())
        c = products.c
        on_date = c.day == latest
        known = func.nullif(func.nullif(c.category, ""), "Unknown")
        result = db.execute(select(
            func.count(case((on_date, 1))), func.sum(case((on_date, c.variants))),
            func.count(case((on_date, known)).distinct()), func.sum(c.eligible),
            func.sum(c.sale), func.sum(c.covered), func.count()
        ).select_from(products)).one()
        styles, variants, categories, eligible, discounted, covered, listings = (int(n or 0) for n in result)
    return dict(as_of=latest, stores=sum(bool(latest and r.latest == latest) for r in rows),
                watched=len(rows), styles=styles, variants=variants, categories=categories,
                eligible=eligible, discounted=discounted, covered=covered, listings=listings)


def load(db, tenant_id, column, compute, response=None):
    start = perf_counter()
    key, rows, fresh = _panel(db, tenant_id)
    saved = db.scalar(select(column).where(Tenant.id == tenant_id)) if rows else None
    hit = bool(saved and saved.get("key") == key)
    if hit:
        result = saved["value"]
    else:
        result = jsonable_encoder(compute(db, rows, fresh))
        if rows:
            # A concurrent refresh may supersede the work. Never label older results
            # with a newer version. A later read always validates the saved key.
            try:
                if _panel(db, tenant_id)[0] == key:
                    db.execute(update(Tenant).where(Tenant.id == tenant_id)
                               .values({column: {"key": key, "value": result}}))
                    db.commit()
            except Exception:
                db.rollback()
                log.warning("report_cache write failed for %s", column.key)
    if response is not None:
        response.headers["X-Report-Cache"] = "hit" if hit else "miss"
    log.info("report_cache name=%s hit=%s ms=%.1f", column.key, hit, 1000 * (perf_counter() - start))
    return result


def counts(db, tenant_id, response=None):
    return load(db, tenant_id, Tenant.report_counts, _counts, response)


def warm(tenant_id=None):
    """Best effort after collection. A cache failure must never fail a snapshot."""
    try:
        import assortment
        import markdown_intelligence
        if tenant_id is None:
            with SessionLocal() as db:
                sql = ("SELECT * FROM digest_tenant_ids()" if db.get_bind().dialect.name == "postgresql"
                       else "SELECT id FROM tenants")
                ids = list(db.scalars(text(sql)))
        else:
            ids = [tenant_id]
        for tid in ids:
            try:
                with SessionLocal(tenant_id=tid) as db:
                    if counts(db, tid)["as_of"]:
                        markdown_intelligence.default_report(db, tid)
                        assortment.default_report(db, tid)
            except Exception:
                log.warning("report_cache precomputation failed, will retry on demand")
    except Exception:
        log.warning("report_cache warming unavailable, using on-demand summaries")
