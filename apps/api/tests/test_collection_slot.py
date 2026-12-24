import pytest
from sqlalchemy import text

from test_scraper import clean, schema  # noqa: F401
import scraper
from db import SessionLocal


def test_collector_skips_concurrent_fetch_and_recovers(monkeypatch):
    cfg = {"url": "https://busy.test/products.json"}
    sid, *_ = scraper._ensure_source(cfg)
    calls = []
    monkeypatch.setattr(scraper, "fetch_feed", lambda *a, **kw: calls.append(a) or scraper.Feed())
    with scraper._collection_slot(sid):
        assert scraper._collect(cfg)["status"] == "skipped"
        assert not calls
        with scraper._collection_slot(sid + 1) as acquired:
            assert acquired
    scraper._collect(cfg)
    assert len(calls) == 1


def test_independent_postgres_transaction_prevents_second_collector():
    with SessionLocal() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("PostgreSQL advisory locks only")
        db.execute(text("SELECT pg_advisory_xact_lock(1885695588, 42)"))
        with scraper._collection_slot(42) as acquired:
            assert not acquired
    with scraper._collection_slot(42) as acquired:
        assert acquired
