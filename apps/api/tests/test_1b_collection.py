"""Build 1B collection reliability tests.

Covers:
- Per-store single retry (progress, result, tenant isolation)
- Duplicate click / simultaneous job guard
- Failure classification (access_denied, transient, partial_catalog)
- Freshness: consecutive misses, runs_last_28d
- 26-hour overdue alert (simulated missed-job)
- Health endpoint returns pages_fetched, error_kind
- Coordination: cron-style run and manual retry do not collide

Run from apps/api:
    /tmp/pendulum429env/bin/python -m pytest tests/test_1b_collection.py
"""

import json
from datetime import datetime, date, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

# Must be imported first: sets DATABASE_URL to a disposable SQLite file at module level.
from test_scraper import Store, clean, product, run, schema  # noqa: F401
from test_signals import no_watchlists  # noqa: F401

import os
os.environ.setdefault("JWT_SECRET", "s" * 32)

import scraper
from db import SessionLocal
from freshness import _consecutive_misses, source_freshness, is_overdue
from manual_refresh import _classify_error
from models import Source, SourceRun, Tenant, Watchlist, WatchlistSource

PASSWORD = "hunter22hunter22"


# ── helpers ──────────────────────────────────────────────────────────────────

def _now():
    return datetime.now(timezone.utc)


def _signup():
    from main import app
    email = f"{uuid4().hex}@test.example"
    r = TestClient(app).post("/auth/register",
                              json={"email": email, "password": PASSWORD, "company": "ACME"})
    assert r.status_code == 201, r.text
    client = TestClient(app)
    r2 = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r2.status_code == 200, r2.text
    client.headers["Authorization"] = r2.headers["Authorization"]
    client.tenant_id = r2.json()["tenant_id"]
    # These accounts must never receive mail in the shared digest test database.
    from models import User
    with SessionLocal(tenant_id=client.tenant_id) as db:
        db.get(User, r2.json()["id"]).digest_unsubscribed = True
        db.commit()
    return client


def _add_source_to_watchlist(client, url: str):
    """Add a source directly in DB (bypass validation for test speed)."""
    with SessionLocal(tenant_id=client.tenant_id) as db:
        source = db.scalar(select(Source).filter_by(canonical_url=url))
        if source is None:
            source = Source(canonical_url=url, platform="shopify", currency="USD")
            db.add(source)
            db.flush()
        # Find or create a watchlist
        wl = db.scalar(select(Watchlist).where(Watchlist.tenant_id == client.tenant_id))
        if wl is None:
            wl = Watchlist(tenant_id=client.tenant_id, name="Test", active=True)
            db.add(wl)
            db.flush()
        if not db.get(WatchlistSource, (wl.id, source.id)):
            db.add(WatchlistSource(watchlist_id=wl.id, source_id=source.id))
        db.commit()
        return source.id


def _add_run(source_id: int, observed_on: date, status: str, complete: bool,
             pages: int = 2, items: int = 5, error: str | None = None):
    at = datetime.combine(observed_on, datetime.min.time()).replace(tzinfo=timezone.utc)
    with SessionLocal() as db:
        run = SourceRun(source_id=source_id, observed_on=observed_on,
                        started_at=at, completed_at=at, status=status,
                        complete=complete, pages_fetched=pages,
                        items_found=items, items_upserted=items,
                        error_message=error)
        db.add(run)
        if status == "success":
            src = db.get(Source, source_id)
            src.last_success = at
        db.commit()


# ── error classification ──────────────────────────────────────────────────────

@pytest.mark.parametrize("msg,expected", [
    ("HTTPError: 403 Forbidden", "access_denied"),
    ("PermissionError: robots.txt disallows the product feed", "access_denied"),
    ("ForbiddenAddress: access denied", "access_denied"),
    ("ConnectionError: boom", "transient"),
    ("HTTPError: 503 Service Unavailable", "transient"),
    ("HTTPError: 429 Too Many Requests", "transient"),
    ("no empty page within 100 pages: Shopify's 25,000 product cap probably truncated the feed",
     "partial_catalog"),
    ("feed returned no products", "empty_feed"),
    ("ValueError: some weird error", "unknown"),
    ("", None),
])
def test_classify_error(msg, expected):
    assert _classify_error(msg) == expected


# ── freshness: consecutive misses ─────────────────────────────────────────────

def test_consecutive_misses_counts_leading_non_success():
    from types import SimpleNamespace

    def run(status, complete):
        return SimpleNamespace(status=status, complete=complete)

    assert _consecutive_misses([]) == 0
    assert _consecutive_misses([run("success", True)]) == 0
    assert _consecutive_misses([run("failed", False), run("success", True)]) == 1
    assert _consecutive_misses([run("partial", False), run("failed", False)]) == 2
    # partial run with no prior success → 2 misses
    assert _consecutive_misses([run("partial", False), run("failed", False),
                                 run("success", True)]) == 2


def test_freshness_includes_run_counts(schema, clean):  # noqa: F811
    now = _now()
    today = now.date()
    with SessionLocal() as db:
        src = Source(canonical_url="https://store.fresh.test", platform="shopify",
                     currency="USD", created_at=now - timedelta(days=30))
        db.add(src)
        db.flush()
        # 25 successful runs: days 3–27 ago. Most recent 3 days (d=0,1,2) failed.
        for d in range(28):
            day = today - timedelta(days=d)
            status = "failed" if d < 3 else "success"
            complete = status == "success"
            at = datetime.combine(day, datetime.min.time()).replace(tzinfo=timezone.utc)
            db.add(SourceRun(source_id=src.id, observed_on=day,
                             started_at=at, completed_at=at,
                             status=status, complete=complete,
                             pages_fetched=2, items_found=5 if complete else 0,
                             items_upserted=5 if complete else 0))
            if status == "success":
                src.last_success = at
        db.commit()
        rows = source_freshness(db, now)

    fresh = next(r for r in rows if "store.fresh.test" in r["source"])
    assert fresh["runs_last_28d"] == 25
    assert fresh["consecutive_misses"] == 3  # most recent 3 days failed
    assert fresh["overdue"] is True  # last success was 3 days ago (d=3 → 72 h), exceeds the 26 h threshold


def test_overdue_at_26_hours(schema, clean):  # noqa: F811
    now = _now()
    with SessionLocal() as db:
        src = Source(canonical_url="https://overdue.test", platform="shopify",
                     currency="USD", created_at=now - timedelta(hours=100))
        db.add(src)
        db.flush()
        last_at = now - timedelta(hours=27)
        db.add(SourceRun(source_id=src.id, observed_on=last_at.date(),
                         started_at=last_at, completed_at=last_at,
                         status="success", complete=True,
                         pages_fetched=1, items_found=3, items_upserted=3))
        src.last_success = last_at
        db.commit()
        rows = source_freshness(db, now)

    row = next(r for r in rows if "overdue.test" in r["source"])
    assert row["overdue"] is True

    # Exactly at 26 hours: not overdue
    with SessionLocal() as db:
        src = db.scalar(select(Source).filter_by(canonical_url="https://overdue.test"))
        boundary_at = now - timedelta(hours=26)
        src.last_success = boundary_at
        db.query(SourceRun).filter_by(source_id=src.id).update({"completed_at": boundary_at})
        db.commit()
        rows = source_freshness(db, now)

    row = next(r for r in rows if "overdue.test" in r["source"])
    assert row["overdue"] is False


# ── health endpoint: pages_fetched, error_kind ────────────────────────────────

def test_watchlist_health_includes_error_kind(schema, clean):  # noqa: F811
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://denied.test")
    _add_run(sid, date.today(), "failed", False, pages=0, items=0,
             error="ForbiddenAddress: access denied (HTTP 403)")

    r = client.get("/watchlists")
    assert r.status_code == 200, r.text
    sources = r.json()[0]["sources"]
    s = next(x for x in sources if x["id"] == sid)
    run = s["last_run"]
    assert run is not None
    assert run["status"] == "failed"
    assert run["error_kind"] == "access_denied"
    assert run["pages_fetched"] == 0
    assert s["consecutive_failures"] >= 0


def test_watchlist_health_partial_catalog(schema, clean):  # noqa: F811
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://huge.test")
    _add_run(sid, date.today(), "partial", False, pages=100, items=24000,
             error="no empty page within 100 pages: Shopify's 25,000 product cap probably truncated the feed")

    r = client.get("/watchlists")
    assert r.status_code == 200, r.text
    source = r.json()[0]["sources"][0]
    assert source["last_run"]["error_kind"] == "partial_catalog"
    assert source["last_run"]["pages_fetched"] == 100
    assert source["last_run"]["items_found"] == 24000


# ── single-store retry ────────────────────────────────────────────────────────

def test_single_store_retry_success(schema, clean, monkeypatch):  # noqa: F811
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://retry.test")
    _add_run(sid, date.today(), "failed", False, error="ConnectionError: timeout")

    calls = []

    def fake_collect(cfg):
        calls.append(cfg["url"])
        return {"complete": True, "items": 7, "pages": 2, "error": None}

    monkeypatch.setattr(scraper, "_collect", fake_collect)
    import enrich
    monkeypatch.setattr(enrich, "categorize_new", lambda sid: None)
    import derived
    monkeypatch.setattr(derived, "refresh", lambda: True)

    # POST returns "running"; background task fires and updates state before next GET
    r = client.post(f"/watchlists/refresh/{sid}")
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "running"

    # Poll for result (background task completes synchronously in TestClient)
    job = client.get(f"/watchlists/refresh/{sid}").json()
    assert job["status"] == "success", job
    assert job["products"] == 7
    assert job["error_kind"] is None
    assert calls == ["https://retry.test/products.json"]


def test_single_store_retry_access_denied(schema, clean, monkeypatch):  # noqa: F811
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://blocked.test")

    def fake_collect(cfg):
        return {"complete": False, "items": 0, "pages": 0,
                "error": "ForbiddenAddress: access denied (HTTP 403)"}

    monkeypatch.setattr(scraper, "_collect", fake_collect)
    import enrich
    monkeypatch.setattr(enrich, "categorize_new", lambda sid: None)

    r = client.post(f"/watchlists/refresh/{sid}")
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "running"

    job = client.get(f"/watchlists/refresh/{sid}").json()
    assert job["status"] == "failed", job
    assert job["error_kind"] == "access_denied"
    assert job["products"] == 0


def test_single_store_retry_partial(schema, clean, monkeypatch):  # noqa: F811
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://partial.test")

    def fake_collect(cfg):
        return {"complete": False, "items": 100, "pages": 10,
                "error": "no empty page within 100 pages: cap"}

    monkeypatch.setattr(scraper, "_collect", fake_collect)
    import enrich
    monkeypatch.setattr(enrich, "categorize_new", lambda sid: None)

    r = client.post(f"/watchlists/refresh/{sid}")
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "running"

    job = client.get(f"/watchlists/refresh/{sid}").json()
    assert job["status"] == "partial", job
    assert job["products"] == 100
    assert job["error_kind"] == "partial_catalog"


def test_single_store_retry_duplicate_click_idempotent(schema, clean, monkeypatch):  # noqa: F811
    """A second POST while the first is still running returns the running job."""
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://slow.test")

    # Pre-seed a running state in the DB
    with SessionLocal(tenant_id=client.tenant_id) as db:
        tenant = db.get(Tenant, client.tenant_id)
        tenant.watchlist_refresh = {
            "status": "idle",
            "retries": {str(sid): {"status": "running", "updated": _now().timestamp() - 10}}
        }
        db.commit()

    r = client.post(f"/watchlists/refresh/{sid}")
    assert r.status_code == 202, r.text
    # Should get back the existing running job
    assert r.json()["status"] == "running"


def test_single_store_retry_rate_limited(schema, clean, monkeypatch):  # noqa: F811
    """A second retry within 60 seconds of a completed one returns 429."""
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://ratelimited.test")

    # Pre-seed a recent completed state
    with SessionLocal(tenant_id=client.tenant_id) as db:
        tenant = db.get(Tenant, client.tenant_id)
        tenant.watchlist_refresh = {
            "status": "idle",
            "retries": {str(sid): {"status": "success", "updated": _now().timestamp() - 10}}
        }
        db.commit()

    r = client.post(f"/watchlists/refresh/{sid}")
    assert r.status_code == 429, r.text


def test_single_store_retry_not_watched_returns_404(schema, clean):  # noqa: F811
    client = _signup()
    r = client.get("/watchlists/refresh/99999")
    assert r.status_code == 404

    r = client.post("/watchlists/refresh/99999")
    assert r.status_code == 404


def test_single_store_retry_scoped_to_tenant(schema, clean, monkeypatch):  # noqa: F811
    """Tenant B cannot retry a source that only Tenant A watches."""
    a = _signup()
    b = _signup()
    sid = _add_source_to_watchlist(a, "https://exclusive.test")

    _add_source_to_watchlist(b, "https://different.test")
    assert b.get(f"/watchlists/refresh/{sid}").status_code == 404
    r = b.post(f"/watchlists/refresh/{sid}")
    assert r.status_code == 404, r.text


def test_single_store_retry_status_includes_last_run(schema, clean, monkeypatch):  # noqa: F811
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://status.test")
    _add_run(sid, date.today(), "partial", False, pages=5, items=50,
             error="ConnectionError: reset")

    r = client.get(f"/watchlists/refresh/{sid}")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "idle"
    assert data["last_run"] is not None
    assert data["last_run"]["status"] == "partial"
    assert data["last_run"]["pages_fetched"] == 5
    assert data["last_run"]["error_kind"] == "transient"


# ── coordination: full refresh and single retry do not collide ─────────────────

def test_single_retry_blocked_while_full_refresh_running(schema, clean, monkeypatch):  # noqa: F811
    """When the full refresh is actively collecting this source, a single retry returns 503."""
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://collide.test")

    import manual_refresh
    with manual_refresh._running_lock:
        manual_refresh._running_sources.add(sid)

    try:
        r = client.post(f"/watchlists/refresh/{sid}")
        assert r.status_code == 503, r.text
    finally:
        with manual_refresh._running_lock:
            manual_refresh._running_sources.discard(sid)


# ── cli freshness exit code ───────────────────────────────────────────────────

def test_cli_freshness_exit_code_reflects_overdue(schema, clean):  # noqa: F811
    import cli
    import db as database

    now = _now()
    with SessionLocal() as db:
        src = Source(canonical_url="https://late.test", platform="shopify",
                     currency="USD", created_at=now - timedelta(hours=100))
        db.add(src)
        db.commit()

    # Exit 1 when overdue
    code = cli.main(["freshness"])
    assert code == 1

    # Mark it collected recently → exit 0
    with SessionLocal() as db:
        src = db.scalar(select(Source).filter_by(canonical_url="https://late.test"))
        at = now - timedelta(hours=1)
        src.last_success = at
        db.add(SourceRun(source_id=src.id, observed_on=at.date(),
                         started_at=at, completed_at=at,
                         status="success", complete=True,
                         pages_fetched=1, items_found=1, items_upserted=1))
        db.commit()

    code = cli.main(["freshness"])
    assert code == 0
