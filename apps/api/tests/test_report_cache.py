"""Build 11. Exercise versioned report reads, cross-tenant isolation and recovery."""
from datetime import timedelta

from test_scraper import clean, schema  # noqa: F401
from test_signals import no_watchlists, observe, watch  # noqa: F401
from test_markdown_intelligence import clients  # noqa: F401

import report_cache
from db import SessionLocal
from models import SourceRun, Tenant, VariantSnapshot, Watchlist


def test_persisted_totals_and_default_report(clients, monkeypatch):
    first, second = clients
    _, sid = observe({"S": ["1@100/100", "1@80/100"], "M": "00"})
    observe({"L": "11"}, title="No reference")
    watch(first, sid)
    report_cache.warm(first.tenant_id)
    with SessionLocal(tenant_id=first.tenant_id) as db:
        tenant = db.get(Tenant, first.tenant_id)
        assert tenant.report_counts and tenant.markdown_report and tenant.assortment_report
    def unexpected(*args):
        raise AssertionError("hit must not recompute counts")
    monkeypatch.setattr(report_cache, "_counts", unexpected)
    for path in ("/assortment/summary", "/markdowns/summary", "/markdowns", "/assortment"):
        r = first.get(path)
        assert r.status_code == 200 and r.headers["X-Report-Cache"] == "hit"
        assert "app;dur=" in r.headers["Server-Timing"]
        assert "no-store" in r.headers["Cache-Control"]
    monkeypatch.undo()
    assert second.get("/markdowns/summary").json()["listings"] == 0
    assert second.get("/assortment/summary").json()["styles"] == 0
    assert first.get("/markdowns/summary").json()["discounted"] == 1
    assert first.get("/markdowns?category=Other").json()["total"] == 0
    assert first.get("/markdowns?days=7").headers.get("X-Report-Cache") is None
    with SessionLocal(tenant_id=first.tenant_id) as db:
        db.query(Watchlist).update({"active": False})
        db.commit()
    assert first.get("/markdowns").json()["all_listings"] == 0


def test_refresh_expiry_and_different_dates(clients):
    c, _ = clients
    _, a = observe({"S": ["1@100/100", "1@80/100"]})
    _, b = observe({"S": ["1@60/120"]}, url="https://b.test")
    watch(c, a, b)
    assert c.get("/assortment/summary").json()["styles"] == 1
    md = c.get("/markdowns/summary").json()
    assert md["listings"] == md["eligible"] == md["covered"] == md["discounted"] == 2
    assert c.get("/markdowns").json()["advertised"]["count"] == 2
    with SessionLocal() as db:
        run = db.query(SourceRun).filter_by(source_id=a).order_by(SourceRun.observed_on.desc()).first()
        run.completed_at += timedelta(seconds=5)
        db.query(VariantSnapshot).filter_by(run_id=run.id).update({"price": 100})
        db.commit()
    assert c.get("/markdowns/summary").json()["discounted"] == 1
    assert c.get("/markdowns").json()["advertised"]["count"] == 1
    with SessionLocal() as db:
        for run in db.query(SourceRun):
            run.completed_at -= timedelta(days=3)
        db.commit()
    assert c.get("/markdowns/summary").json()["eligible"] == 0
    assert c.get("/markdowns").json()["total"] == 0


def test_cache_write_failure_returns_fresh_totals(clients, monkeypatch):
    c, _ = clients
    _, sid = observe({"S": "1"})
    watch(c, sid)
    def unavailable(*args):
        raise RuntimeError("simulated write failure")
    monkeypatch.setattr(report_cache, "update", unavailable)
    assert c.get("/assortment/summary").json()["styles"] == 1
    assert c.get("/markdowns").json()["total"] == 1
