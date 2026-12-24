from datetime import timedelta
import json
import re
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from test_scraper import DAY1, Store, clean, product, run, schema  # noqa: F401
import cli
import digest
import digest_email
from db import SessionLocal
from models import Source, SourceRun, Tenant, Watchlist, WatchlistSource


@pytest.fixture
def watched(run, monkeypatch):
    monkeypatch.setattr(digest, "today", lambda: DAY1.date())
    run({"shop.test": Store([product(1, title="<Linen>")]), "other.test": Store([product(2)])})
    with SessionLocal(tenant_id=1) as db:
        source = db.scalar(select(Source.id).where(Source.canonical_url == "https://shop.test"))
        watch = Watchlist()
        db.add(watch)
        db.flush()
        db.add(WatchlistSource(watchlist_id=watch.id, source_id=source))
        db.commit()
    yield
    with SessionLocal(tenant_id=1) as db:
        db.query(WatchlistSource).delete()
        db.query(Watchlist).delete()
        db.commit()


def test_cold_start_and_changes(watched, run):
    with SessionLocal(tenant_id=1) as db:
        first = digest.daily_digest(db, 1)
        data = first["watchlist"]
        assert data["new_products"]["count"] == data["markdowns"]["count"] == 1
        assert data["restocks"]["count"] is data["price_drops"]["count"] is None
        html = digest_email.render_html(first, "https://example.com")
        assert "&lt;Linen&gt;" in html and "other.test" not in html
        assert digest.daily_digest(db, 2)["watchlist"]["source_count"] == 0
    changed = product(1)
    changed["variants"][0]["price"] = "70.00"
    changed["variants"][1]["available"] = True
    day2 = DAY1 + timedelta(days=1)
    run(Store([changed, product(3)]), at=day2)
    with SessionLocal(tenant_id=1) as db:
        data = digest.daily_digest(db, 1, day2.date())["watchlist"]
        assert data["restocks"]["count"] == data["price_drops"]["count"] == 1
        assert data["markdowns"]["count"] == 2
        assert data["new_products"]["items"][0]["title"] == "Dress 3"
        week = digest.weekly_digest(db, 1, day2.date())
        assert week == digest.weekly_digest(db, 1, day2.date())
        json.dumps(week)
        assert len(week["market"]["categories"]) == 2
        row, = week["watchlist"]["categories"]
        assert row["product_change"] == 1 and row["price_change"] == "-2.50"
        assert week["watchlist"]["events"][0]["event_type"] == "restock"
        db.query(SourceRun).filter_by(observed_on=DAY1.date()).update({"complete": False})
        db.flush()
        if db.get_bind().dialect.name == "postgresql":  # materialized there, plain views on SQLite
            db.execute(text("SELECT refresh_derived_views()"))
        assert digest.daily_digest(db, 1, day2.date())["watchlist"]["price_drops"]["count"] is None
        assert digest.weekly_digest(db, 1, day2.date())["watchlist"]["events"] == []


def test_preview_send_and_opt_out(watched, monkeypatch, capsys):
    import embeddings
    monkeypatch.setattr(embeddings, "ensure_schema", lambda: None)
    from main import app
    for key, value in dict(JWT_SECRET="s" * 32, FROM_EMAIL="alerts@example.com",
                           PUBLIC_API_URL="https://api.example.com", SMTP_HOST="smtp.example.com",
                           SMTP_USER="mail", SMTP_PASSWORD="pw", SMTP_PORT="587").items():
        monkeypatch.setenv(key, value)
    smtp = MagicMock()
    monkeypatch.setattr(digest_email.smtplib, "SMTP", smtp)
    transport = smtp.return_value.__enter__.return_value
    client = TestClient(app)
    assert client.get("/digest/preview").status_code == 401
    credentials = dict(email="digest@example.com", password="long test password")
    assert client.post("/auth/register", json=credentials).status_code == 201
    login = client.post("/auth/login", json=credentials)
    client.headers["Authorization"] = login.headers["Authorization"]
    assert client.get("/digest/preview").json()["watchlist"]["categories"] == []
    assert client.get("/digest/preview?cadence=daily").json()["watchlist"]["source_count"] == 0
    assert client.post("/digest/send-test?recipient=other@example.com").status_code == 200
    transport.starttls.assert_called_once()
    transport.login.assert_called_once_with("mail", "pw")
    message = transport.send_message.call_args.args[0]
    assert message["To"] == credentials["email"]
    link = re.search(r'href="https://api.example.com([^"]+)"', message.get_content())[1]
    public = TestClient(app)
    assert public.get(link).status_code == 200
    assert public.post(link + "bad").status_code == 400
    capsys.readouterr()
    assert cli.main(["digest-daily"]) == 0
    assert json.loads(capsys.readouterr().out)["sent"] == 0  # Free is weekly only
    tid = login.json()["tenant_id"]
    with SessionLocal(tenant_id=tid) as db:
        db.get(Tenant, tid).plan = "pro"
        db.commit()
    assert cli.main(["digest-daily"]) == 0
    assert json.loads(capsys.readouterr().out)["sent"] == 1
    assert public.post(link).status_code == 200
    assert cli.main(["digest-weekly"]) == 0
    assert json.loads(capsys.readouterr().out)["sent"] == 0


def test_weekly_reads_derived_relations_and_bounds_window(watched):
    with SessionLocal(tenant_id=1) as db:
        source = digest.watched_sources(db, 1)[0]
        db.execute(text("""CREATE TEMP TABLE daily_source_category_agg (
            source_id integer, observed_on date, category text, product_count integer, avg_price numeric)"""))
        db.execute(text("""CREATE TEMP TABLE availability_transitions (
            source_id integer, observed_on date, event_type text)"""))
        for offset in (-7, -6, 0, 1):
            params = dict(s=source, day=(DAY1.date() + timedelta(days=offset)).isoformat(), n=12 + offset)
            db.execute(text("""INSERT INTO daily_source_category_agg
                VALUES (:s, :day, 'Shoes', :n, 12.70)"""), params)
            db.execute(text("INSERT INTO availability_transitions VALUES (:s, :day, 'sellout')"), params)
        report = digest.weekly_digest(db, 1)
        row, = report["watchlist"]["categories"]
        assert row["category"] == "Shoes" and row["product_change"] == 6
        assert report["market"]["events"][0]["events"] == 2
        db.execute(text("DROP TABLE daily_source_category_agg"))
        db.execute(text("DROP TABLE availability_transitions"))
        db.commit()


def test_cron_tenant_isolation_and_failure_continuation(watched, monkeypatch):
    from models import Tenant, User

    # Seed only enabled accounts and clean up even if an assertion fails.
    with SessionLocal() as db:
        other = db.execute(Tenant.__table__.insert()).inserted_primary_key[0]
        db.commit()
    try:
        for tid in (1, other):
            with SessionLocal(tenant_id=tid) as db:
                db.add(User(name="reader", email=f"reader{tid}@example.com", password_hash="enabled"))
                db.commit()
        seen = {}

        def send(report, tid, uid, recipient):
            seen[tid] = (recipient, report["watchlist"]["source_count"])
            if tid == 1:
                raise OSError("SMTP offline")

        monkeypatch.setattr(digest_email, "send", send)
        result = digest_email.deliver("weekly")
        assert result == {"status": "failed", "sent": 1, "failed": 1, "tenant_errors": 0}
        assert seen == {1: ("reader1@example.com", 1), other: (f"reader{other}@example.com", 0)}
    finally:
        for tid in (1, other):
            with SessionLocal(tenant_id=tid) as db:
                db.query(User).filter_by(email=f"reader{tid}@example.com").delete()
                db.commit()
        with SessionLocal() as db:
            db.execute(Tenant.__table__.delete().where(Tenant.id == other))
            db.commit()
