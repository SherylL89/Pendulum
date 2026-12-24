"""Collector tests against a mock Shopify store and the real Alembic schema.

    pip install pytest && python -m pytest tests        (from apps/api; uses temporary SQLite)
    TEST_DATABASE_URL=postgresql://... python -m pytest tests   (an EMPTY, disposable database)
"""

import gzip
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

API = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API))
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mkdtemp()}/test.db"

from curl_cffi.requests import Headers, Response, Session
from curl_cffi.requests.exceptions import ConnectionError
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

import scraper
from db import SessionLocal
from models import DiscoveryCandidate, ProductV2, RawFeedArchive, Source, SourceRun, Variant, VariantSnapshot

DAY1 = datetime(2026, 12, 23, 6, tzinfo=timezone.utc)


@pytest.fixture(scope="session", autouse=True)
def schema():
    cfg = Config(str(API / "alembic.ini"))
    cfg.set_main_option("script_location", str(API / "migrations"))
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def clean():
    with SessionLocal() as db:
        for model in (DiscoveryCandidate, VariantSnapshot, SourceRun, RawFeedArchive, Variant, ProductV2, Source):
            db.query(model).delete()
        db.commit()


def product(pid, **over):
    return {
        "id": pid, "title": f"Dress {pid}", "handle": f"dress-{pid}", "vendor": "Real Brand",
        "product_type": "Dresses", "tags": ["color: Red"], "body_html": "",
        "published_at": "2026-01-02T10:00:00-05:00", "created_at": "2025-12-01T00:00:00Z",
        "images": [{"src": f"https://cdn/{pid}.jpg"}],
        "options": [{"name": "Color", "position": 1}, {"name": "Size", "position": 2}],
        "variants": [
            {"id": pid * 10 + 1, "option1": "Red", "option2": "S", "sku": "A", "available": True,
             "price": "80.00", "compare_at_price": "100.00"},
            {"id": pid * 10 + 2, "option1": "Red", "option2": "M", "sku": "B", "available": False,
             "price": "100.00", "compare_at_price": None},
        ], **over}


def response_for(status, *, text="", payload=None, headers=None):
    response = Response()
    response.status_code = status
    response.ok = status < 400
    response.headers = Headers(headers or {})
    response.content = (json.dumps(payload) if payload is not None else text).encode()
    return response


class Store:
    """Mock Shopify. `pages[n]` is a product list, a Response, or an Exception."""

    def __init__(self, *pages, robots="", meta={"currency": "GBP"}):
        self.pages, self.robots, self.meta, self.requests = list(pages), robots, meta, []

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path
        if path == "/robots.txt":
            return self.robots if isinstance(self.robots, Response) else response_for(200, text=self.robots)
        if path == "/meta.json":
            return response_for(200, payload=self.meta)
        n = int(request.params.get("page", 1))
        page = self.pages[n - 1] if n <= len(self.pages) else []
        if isinstance(page, Exception):
            raise page
        return page if isinstance(page, Response) else response_for(200, payload={"products": page})


@pytest.fixture
def run(monkeypatch):
    sleeps = []
    monkeypatch.setattr(scraper.time, "sleep", sleeps.append)

    def _run(stores, at=DAY1, **cfg):
        stores = stores if isinstance(stores, dict) else {"shop.test": stores}
        def respond(client, url, *, params):
            request = SimpleNamespace(url=urlsplit(url), params=params or {}, headers=client.headers)
            return stores[request.url.hostname](request)

        monkeypatch.setattr(scraper.socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("8.8.8.8", 0))])
        monkeypatch.setattr(Session, "get", respond)
        monkeypatch.setattr(scraper, "_now", lambda: at)
        monkeypatch.setattr(scraper, "SOURCES", [
            {"url": f"https://{host}/products.json", **cfg} for host in stores])
        return scraper.snapshot()
    _run.sleeps = sleeps
    return _run


def rows(model):
    with SessionLocal() as db:
        return db.scalars(select(model).order_by(model.id)).all()


def test_full_run_maps_feed_to_v2_schema(run):
    store = Store([product(1), product(2)], [product(3)])
    out = run(store)
    assert (out["mode"], out["items"], out["failures"]) == ("live", 3, [])

    source, = rows(Source)
    assert (source.canonical_url, source.platform, source.currency) == ("https://shop.test", "shopify", "GBP")
    assert source.robots_txt_checked_at

    r, = rows(SourceRun)
    assert (r.status, r.complete, r.pages_fetched, r.items_found, r.items_upserted, r.error_message) == (
        "success", True, 3, 3, 3, None)

    p = rows(ProductV2)[0]
    assert (p.external_id, p.handle, p.vendor, p.title, p.raw_category, p.image_url) == (
        "1", "dress-1", "Real Brand", "Dress 1", "Dresses", "https://cdn/1.jpg")
    published = p.published_at if p.published_at.tzinfo else p.published_at.replace(tzinfo=timezone.utc)  # SQLite
    assert published == datetime(2026, 1, 2, 15, tzinfo=timezone.utc)
    assert p.normalized_category is None and p.enriched is False

    assert [(v.external_id, v.size, v.color, v.sku) for v in rows(Variant)[:2]] == [
        ("11", "S", "Red", "A"), ("12", "M", "Red", "B")]
    snaps = rows(VariantSnapshot)
    assert [(s.available, s.price, s.compare_at_price) for s in snaps[:2]] == [
        (True, Decimal("80"), Decimal("100")), (False, Decimal("100"), None)]
    assert [s.feed_position for s in snaps] == [0, 0, 1, 1, 2, 2]  # continues across pages

    a, = rows(RawFeedArchive)
    pages = json.loads(gzip.decompress(a.response_body))
    assert [len(p["products"]) for p in pages] == [2, 1, 0] and a.pages == 3 and a.bytes_raw > 0

    assert all(q.headers["user-agent"] == scraper.USER_AGENT for q in store.requests)
    assert len(run.sleeps) == len(store.requests) - 1 and all(1 <= s <= 2 for s in run.sleeps)


def test_next_day_updates_in_place_and_keeps_enrichment(run):
    run(Store([product(1)]))
    with SessionLocal() as db:
        db.scalars(select(ProductV2)).one().normalized_category = "Dress"
        db.commit()
    run(Store([product(1, title="Renamed")]), at=DAY1 + timedelta(days=1))
    p, = rows(ProductV2)
    assert (p.title, p.normalized_category) == ("Renamed", "Dress")
    assert p.last_seen_at - p.first_seen_at == timedelta(days=1)
    assert len(rows(Variant)) == 2 and len(rows(VariantSnapshot)) == 4 and len(rows(SourceRun)) == 2


def test_same_title_and_vendor_stay_separate_products(run):
    run(Store([product(1, title="Tee"), product(2, title="Tee")]))
    assert len(rows(ProductV2)) == 2


@pytest.mark.parametrize("pages, message", [
    ([[]], "no products"),
    ([response_for(403)], "403"),
    ([response_for(200, text="<html>password</html>")], "not a Shopify product feed"),
    ([[{"id": 1, "title": "No variants"}]], "skipped 1 products"),
])
def test_nothing_collected_is_failed(run, pages, message):
    out = run(Store(*pages))
    r, = rows(SourceRun)
    assert (out["mode"], r.status, r.complete) == ("failed", "failed", False)
    assert message in r.error_message
    assert not rows(VariantSnapshot)


def snapshot_state():
    return [(s.variant_id, s.run_id, s.available, s.price, s.feed_position) for s in rows(VariantSnapshot)]


@pytest.mark.parametrize("retry", [
    [[product(9), product(1, variants=[{"id": 11, "available": False, "price": "1"}])], response_for(403)],
    [response_for(403)],
])
def test_worse_retry_changes_nothing(run, retry):
    run(Store([product(1)]))
    before = snapshot_state()
    out = run(Store(*retry), at=DAY1 + timedelta(hours=2))
    r, = rows(SourceRun)
    assert (r.status, r.complete, r.items_found, r.error_message) == ("success", True, 1, None)
    assert snapshot_state() == before and len(rows(ProductV2)) == 1
    assert out["sources"][0]["kept_earlier_run"] and out["failures"]


def test_failed_retry_keeps_partial_run(run):
    run(Store([product(1)], response_for(403)))
    run(Store(response_for(403)))
    r, = rows(SourceRun)
    assert (r.status, r.complete, r.items_upserted) == ("partial", False, 1)


def test_complete_retry_replaces_partial_run(run):
    run(Store([product(1), product(2)], response_for(403)))
    run(Store([product(2)]))
    r, = rows(SourceRun)
    assert (r.status, r.complete, r.error_message) == ("success", True, None)
    assert len(rows(VariantSnapshot)) == 2  # product 1's partial snapshots are gone
    assert len(rows(RawFeedArchive)) == 2


def test_product_cap_is_incomplete(run, monkeypatch):
    monkeypatch.setattr(scraper, "MAX_PAGES", 2)
    run(Store([product(1)], [product(2)], [product(3)]))
    r, = rows(SourceRun)
    assert (r.status, r.complete, r.items_found) == ("partial", False, 2) and "cap" in r.error_message


def test_overlapping_and_repeated_pages(run):
    run(Store([product(1), product(2)], [product(2), product(3)]))
    r, = rows(SourceRun)
    assert (r.complete, r.items_found) == (True, 3)
    run(Store([product(1)], [product(1)]), at=DAY1 + timedelta(days=1))
    assert (rows(SourceRun)[1].status, rows(SourceRun)[1].complete) == ("partial", False)


def test_transient_errors_are_retried(run):
    store = Store([product(1)])
    flaky = [response_for(429, headers={"retry-after": "7"}), ConnectionError("boom")]

    def handler(request):
        if request.url.path == "/products.json" and flaky:
            failure = flaky.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        return store(request)
    run(handler)
    assert rows(SourceRun)[0].complete and 7 in run.sleeps


def test_sources_are_isolated(run, monkeypatch):
    real = scraper._write_items

    def write(db, source_id, r, items, seen_at):
        real(db, source_id, r, items, seen_at)
        if items[0]["external_id"] == "2":
            raise RuntimeError("db exploded")
    monkeypatch.setattr(scraper, "_write_items", write)
    out = run({"a.test": Store([product(1)]), "b.test": Store([product(2)]),
               "c.test": Store(ConnectionError("down")), "d.test": Store([product(4)])})
    assert [r.status for r in rows(SourceRun)] == ["success", "failed", "failed", "success"]
    assert "db exploded" in rows(SourceRun)[1].error_message and "down" in rows(SourceRun)[2].error_message
    assert [p.external_id for p in rows(ProductV2)] == ["1", "4"]  # b rolled back whole
    assert len(rows(RawFeedArchive)) == 3                          # but its raw feed survives
    assert len(out["failures"]) == 2


@pytest.mark.parametrize("robots, message", [
    ("User-agent: *\nDisallow: /*.json", "robots.txt disallows"), (response_for(503), "503")])
def test_robots_is_respected(run, robots, message):
    store = Store([product(1)], robots=robots)
    run(store)
    assert message in rows(SourceRun)[0].error_message
    assert all(q.url.path == "/robots.txt" for q in store.requests)


def test_currency_is_never_guessed(run):
    run(Store([product(1)], meta={}))
    assert rows(Source)[0].currency == "XXX" and rows(SourceRun)[0].complete
    run(Store([product(1)]), currency="eur")
    assert rows(Source)[0].currency == "EUR"
    run(Store([product(1)]), currency="USD")
    assert rows(Source)[0].currency == "EUR"


def test_html_and_inactive_sources(run, monkeypatch):
    monkeypatch.setattr(scraper, "SOURCES", [{"url": "https://zara.test/bags.html"}])
    scraper.snapshot()
    assert "unsupported platform" in rows(SourceRun)[0].error_message
    run(Store([product(1)]))
    with SessionLocal() as db:
        db.query(Source).update({"status": "blocked"})
        db.commit()
    store = Store([product(1)])
    out = run(store)
    assert out["sources"][0]["status"] == "skipped" and not store.requests


def test_parse_edge_cases():
    base = {"id": 5, "available": True, "price": "10"}
    items = scraper.parse_shopify([
        product(1, options=["Title"], variants=[base, {**base, "id": 6, "available": None},
                                                {**base, "id": 7, "price": None},
                                                {**base, "id": 8, "price": "NaN"}, base],
                tags="colour: Navy, category:Knitwear", images=[]),
        product(2, options=[{"name": "Band Size", "position": 1}, {"name": "Cup Size", "position": 2}],
                tags=["color:Red", "color:Blue"],
                variants=[{**base, "option1": "34", "option2": "B", "compare_at_price": "0.00"}]),
    ])
    first, second = items
    assert [v["external_id"] for v in first["variants"]] == ["5"]
    assert (first["variants"][0]["color"], first["raw_category"], first["image_url"]) == ("Navy", "Knitwear", None)
    v = second["variants"][0]
    assert (v["size"], v["color"], v["compare_at_price"]) == ("34 / B", None, None)


def test_discount_is_per_variant():
    a, b = scraper.parse_shopify([product(1)])[0]["variants"]
    assert (a["discount_pct"], b["discount_pct"]) == (20.0, 0.0)


@pytest.mark.parametrize("url", [
    "https://Shop.test/products.json", "http://shop.test/products.json?limit=250&page=2", "shop.test/"])
def test_canonical_url(url):
    assert scraper.canonical_url(url) == "https://shop.test"


def test_health_counts_attempts_even_when_retaining_good_snapshot(run):
    run(Store([]))
    run(Store([product(1)]))
    assert rows(Source)[0].consecutive_failures == 0
    for _ in range(6):
        run(Store([]))
    assert rows(Source)[0].status == "active"
    run(Store([]))
    source, = rows(Source)
    assert source.status == "blocked" and source.consecutive_failures == 7
    assert source.last_success and source.last_failure and source.blocked_since
    assert rows(SourceRun)[0].complete
    store = Store([product(2)])
    assert run(store)["sources"][0]["status"] == "skipped"
    assert not store.requests


def test_discovery_and_admin_routes(run, monkeypatch, capsys):
    import auth
    import cli
    import discovery
    from main import app
    from fastapi.testclient import TestClient

    run(Store([product(1)]))
    assert not rows(DiscoveryCandidate)
    run(Store([product(1), product(2, vendor="REAL  brand"), product(3, vendor="Other")]))
    assert sorted(c.vendor_key for c in rows(DiscoveryCandidate)) == ["other", "real brand"]
    with SessionLocal() as db:
        db.query(DiscoveryCandidate).delete()
        db.commit()
    capsys.readouterr()
    for added in (2, 0):
        assert cli.main(["discover"]) == 0
        assert json.loads(capsys.readouterr().out)["added"] == added

    calls = []
    monkeypatch.setenv("OPERATOR_TENANT_ID", "1")

    async def fake_validate(url):
        calls.append(url)
        name = "Other" if url == "https://other.com" else "Real Brand"
        return discovery.UNSUPPORTED | dict(trackable=True, platform="shopify", store_name=name, reason=None)

    monkeypatch.setattr(discovery, "validate_url", fake_validate)
    path = "/discovery/candidates"
    with TestClient(app) as client:
        profile = auth.Profile(id=1, tenant_id=1, email="a@example.com", name="a", role="member")
        monkeypatch.setattr(auth, "authenticate", lambda header: profile)
        assert client.get(path).status_code == client.get("/sources/health").status_code == 403
        assert client.post(path + "/1/probe").status_code == 403
        assert client.post("/sources/validate", json={"url": "shop.test"}).json()["trackable"]
        profile.role = "admin"
        assert client.get("/sources/health").json()[0]["consecutive_failures"] == 0
        first, second = client.get(path).json()
        assert first["status"] == "pending" and first["discovered_from"] == rows(Source)[0].id
        assert client.post(f"{path}/{first['id']}/probe").json()["store_url"] == "https://other.com"
        assert client.post(path + "/999999/probe").status_code == 404
    assert cli.main(["probe-candidates"]) == 0
    assert cli.main(["probe-candidates"]) == 0
    assert calls == ["shop.test", "https://other.com", "https://realbrand.com"]
    assert all(c.status == "trackable" for c in rows(DiscoveryCandidate))


def test_complete_same_day_refresh_preserves_previous_day(run):
    run(Store([product(1)]))
    first = {(s.variant_id, s.price, s.run_id) for s in rows(VariantSnapshot)}
    tomorrow = DAY1 + timedelta(days=1)
    run(Store([product(1), product(2)]), at=tomorrow)
    run(Store([product(2)]), at=tomorrow + timedelta(minutes=1))
    snapshots = rows(VariantSnapshot)
    assert len(rows(SourceRun)) == 2
    assert {(s.variant_id, s.price, s.run_id) for s in snapshots if s.observed_on == DAY1.date()} == first
    assert len([s for s in snapshots if s.observed_on == tomorrow.date()]) == 2
