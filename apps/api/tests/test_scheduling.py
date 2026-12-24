import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import cli


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    from models import Source, SourceRun

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Source.__table__.create(engine)
    SourceRun.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_freshness(db, monkeypatch, capsys):
    import embeddings
    monkeypatch.setattr(embeddings, "ensure_schema", lambda: None)
    import auth
    from main import app, get_db
    from freshness import source_freshness
    from models import Source, SourceRun
    import db as database

    monkeypatch.setattr(database, "SessionLocal", lambda: Session(db.bind))
    assert cli.main(["freshness"]) == 1  # empty inventory
    capsys.readouterr()
    now = datetime.now(timezone.utc).replace(hour=12)
    for name in ["blocked", "current", "just added", "missing", "old"]:
        db.add(Source(canonical_url=name, platform="shopify", currency="USD",
                      created_at=now - timedelta(hours=1 if name == "just added" else 100),
                      status="blocked" if name == "blocked" else "active"))
    db.flush()
    for name, hours, status in [("current", 26, "success"), ("old", 49, "success"),
                                ("old", 1, "partial"), ("missing", 1, "failed")]:
        at = now - timedelta(hours=hours)
        source = db.query(Source).filter_by(canonical_url=name).one()
        db.add(SourceRun(source_id=source.id, observed_on=at.date(), started_at=at,
                         completed_at=at, status=status, complete=status == "success", items_found=1))
    db.commit()
    def basic(row):
        return {key: row[key] for key in ("source", "last_run", "overdue")}

    health = source_freshness(db, now)
    assert [r["runs_last_28d"] for r in health] == [1, 0, 0, 1]
    assert health[-1]["consecutive_misses"] == 2  # one skipped day and a partial day
    assert [basic(row) for row in health] == [
        {"source": "current", "last_run": now - timedelta(hours=26), "overdue": False},
        {"source": "just added", "last_run": None, "overdue": False},
        {"source": "missing", "last_run": None, "overdue": True},
        {"source": "old", "last_run": now - timedelta(hours=49), "overdue": True},
    ]
    monkeypatch.setenv("OPERATOR_TENANT_ID", "1")
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    with TestClient(app) as client:
        path = "/health/freshness"
        assert client.get(path).status_code == 401
        for role, status in (("member", 403), ("admin", 200)):
            profile = auth.Profile(id=1, tenant_id=1, email="a@example.com", name="a", role=role)
            monkeypatch.setattr(auth, "authenticate", lambda header, profile=profile: profile)
            res = client.get(path)
            assert res.status_code == status
        assert basic(res.json()[2]) == {"source": "missing", "last_run": None, "overdue": True}
    assert cli.main(["freshness"]) == 1
    assert json.loads(capsys.readouterr().out)["sources"][3]["overdue"]
    db.query(SourceRun).filter_by(status="success").update({"completed_at": now})
    db.query(Source).filter_by(canonical_url="missing").update({"status": "removed"})
    db.commit()
    assert cli.main(["freshness"]) == 0


@pytest.mark.parametrize("status,code", [("success", 0), ("partial", 1), ("failed", 1)])
def test_collect(monkeypatch, capsys, status, code, db):
    import enrich
    import scraper
    row = {"url": "store", "status": status, "items": 4 if status != "failed" else 0}
    monkeypatch.setattr(scraper, "snapshot", lambda: {
        "mode": "live" if row["items"] else "failed", "items": row["items"],
        "sources": [row], "failures": [] if status == "success" else [row],
        "derived_refreshed": True,
    })
    monkeypatch.setattr(enrich, "run", lambda: {"enriched": 4})
    assert cli.main(["collect"]) == code
    report = json.loads(capsys.readouterr().out)
    assert report["enrichment"] == {"enriched": 4}
    assert report["duration_seconds"] >= 0
    assert report["sources"] == [{"source": "store", "status": status, "items": row["items"]}]

    def broken():
        raise RuntimeError("model offline")

    monkeypatch.setattr(enrich, "run", broken)
    assert cli.main(["collect"]) == code  # enrichment never decides the outcome
    assert json.loads(capsys.readouterr().out)["enrichment"] == {"error": "RuntimeError"}
