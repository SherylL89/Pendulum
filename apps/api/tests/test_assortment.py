"""Build 4. Offline collector fixtures and a standalone router."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_scraper import clean, schema  # noqa: F401
from test_signals import at, day, no_watchlists, observe, watch  # noqa: F401

import assortment
import auth
from db import SessionLocal
from models import Source, SourceRun, User


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", '{"https://shop.test":"US","https://b.test":"CA"}')
    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(assortment.router)
    app.middleware("http")(auth.require_session)
    c = TestClient(app)
    assert c.get("/assortment").status_code == 401
    body = {"email": "assortment@example.com", "password": "very long password"}
    c.post("/auth/register", json=body)
    c.headers["Authorization"] = c.post("/auth/login", json=body).headers["Authorization"]
    c.tenant_id = c.get("/auth/me").json()["tenant_id"]
    with SessionLocal(tenant_id=c.tenant_id) as db:
        db.get(User, c.get("/auth/me").json()["id"]).digest_unsubscribed = True
        db.commit()
    return c


def report(c, **params):
    r = c.get("/assortment", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_scope_and_no_data(client):
    _, other = observe({"S": "1"}, url="https://other.test", title="Secret")
    _, inactive = observe({"S": "1"}, url="https://inactive.test")
    watch(client, inactive, active=False)
    assert report(client)["stores"] == []
    _, active = observe({"S": "1"}, partial=(1,))
    watch(client, active)
    assert report(client)["as_of"] is None
    d = report(client, source_id=other)
    assert d["items"] == [] and len(d["stores"]) == 1
    assert "Secret" not in str(d)


def test_baseline_repeat_absence_and_relist(client):
    _, sid = observe({"S": "1" * 30})
    observe({"S": "-" * 28 + "11"}, title="New")
    observe({"S": "-" * 29 + "1", "M": "-" * 29 + "1"}, title="Once")
    observe({"S": "-" * 27 + "111"}, title="Too early")
    observe({"S": "1" + "-" * 28 + "1"}, title="Relist")
    observe({"S": "1" * 29 + "-"}, title="Gone")
    watch(client, sid)
    d = report(client)
    rows = {r["title"]: r for r in d["items"]}
    assert d["metrics"]["new"] == d["by_category"][0]["new"] == 1
    assert rows["New"]["first"] == day(29).isoformat()
    assert rows["New"]["age"] == 1 and rows["New"]["sightings"] == 2
    assert rows["Once"]["status"] == "pending"
    assert rows["Too early"]["status"] == "baseline"
    assert rows["Relist"]["status"] == "returning"
    assert d["missing"] == 1 and report(client, status="missing")["items"][0]["title"] == "Gone"
    assert report(client, offset=1, limit=1)["items"] == d["items"][1:2]


def test_incomplete_day_cannot_supply_baseline_or_relist(client):
    _, sid = observe({"S": "1" * 30}, partial=(20,))
    observe({"S": "-" * 28 + "11"}, title="Short")
    watch(client, sid)
    d = report(client)
    assert d["metrics"]["new"] == d["metrics"]["returning"] == 0
    assert d["items"][0]["baseline"] == 27


def test_same_panel_and_color_depth(client):
    _, a = observe({("S", " Navy "): "11", ("L", "NAVY"): "11", ("S", "Red"): "-1"},
                   title="Linen wrap dress")
    observe({"S": "-1"}, title="A skirt", category="Skirts")
    _, b = observe({"S": "-1"}, missing_runs=(1,), url="https://b.test")
    _, c = observe({"S": "1"}, url="https://c.test")
    watch(client, a, b, c)
    d = report(client)
    assert d["matched"] == 1 and d["current_matched"] == 2 and d["previous"] == 1
    assert d["mix"][0]["delta"] == -50 and d["mix"][0]["count"] == 2
    assert d["metrics"]["styles"] == 3 and d["metrics"]["colors"] == 2
    d = report(client, material="linen", silhouette="wrap", color="navy", dimension="color")
    assert d["total"] == 1 and d["items"][0]["color"] == ["navy", "red"]
    assert d["items"][0]["color_history"]["red"]["first"] == day(2).isoformat()
    assert report(client, color="red")["previous"] == 0


def test_price_scope_and_censoring(client):
    _, a = observe({"S": ["1@100/100", "1@90/100"], "M": ["0@1", "1@0"]})
    observe({"S": ["1@80/100", "1@70/100"]}, title="Already on sale")
    observe({"S": ["1@80/80", "-"], "L": ["-", "1@50/50"]}, title="Switch")
    observe({"S": "11"}, title="No reference")
    _, b = observe({"S": ["1@10/10", "1@10/10"]}, url="https://b.test")
    _, c = observe({"S": "11"}, url="https://unverified.test")
    watch(client, a, b, c)
    d = report(client)
    assert [(r["scope"], r["min"]) for r in d["prices"]] == [("CA · USD", 10), ("US · USD", 50)]
    assert d["metrics"]["cuts"] == 1 and d["metrics"]["median_cut"] == 1
    assert d["metrics"]["censored"] == 2 and d["metrics"]["discounted"] == 1
    assert d["metrics"]["unknown"] == 1 and d["metrics"]["unmeasured"] == 1
    assert report(client, timing="observed cut")["items"][0]["price"] == 90
    with SessionLocal() as db:
        db.query(Source).filter_by(id=b).update({"currency": "XXX"})
        db.query(SourceRun).filter_by(source_id=a).update({"completed_at": at(1).replace(year=2000)})
        db.commit()
    assert report(client)["prices"] == []


def test_persistence_and_gaps(client):
    _, sid = observe({"S": ["1@100/100"] * 8})
    observe({"S": ["1@100/100"] * 5 + ["-", "1@70/100", "1@70/100"]}, title="Gap")
    observe({"S": ["1@100/100"] * 7 + ["1@70/100"]}, title="Cut")
    watch(client, sid)
    m = report(client)["metrics"]
    assert m["held"] == 1 and m["assessed"] == 2 and m["censored"] == 2


def test_old_relist_and_color_history(client):
    _, sid = observe({("S", "Blue"): "1" + "-" * 91 + "11",
                      ("L", " BLUE "): "-" * 92 + "11"}, title="Older")
    observe({("S", "red"): "-" * 90 + "1-11", ("M", "green"): "-" * 90 + "11--"},
            title="Colors")
    watch(client, sid)
    d = report(client)
    rows = {r["title"]: r for r in d["items"]}
    assert rows["Older"]["truncated"] and rows["Older"]["status"] == "returning"
    assert rows["Older"]["color_history"]["blue"]["sightings"] == 2
    history = rows["Colors"]["color_history"]
    assert history["red"]["status"] == "returning" and history["red"]["sightings"] == 3
    assert history["green"]["status"] == "missing"


def test_market_filter_selects_own_dates_and_first_cut(client):
    _, a = observe({"S": ["1@100/100", "1@100/100", "1@90/100", "1@50/100"]})
    _, b = observe({"S": "11"}, url="https://b.test")
    watch(client, a, b)
    assert report(client, scope="CA · USD")["as_of"] == day(2).isoformat()
    t = report(client)["items"][0]["timing"]
    assert t["days"] == 2 and t["before"] == 100 and t["after"] == 90


def test_summary_and_cached_filter_refresh(client, monkeypatch):
    from datetime import timedelta
    from models import ProductV2
    assortment._cache.clear()
    _, sid = observe({"S": "11", "M": "01"}, title="Original")
    _, other = observe({"S": "11"}, url="https://other.test", title="Private")
    watch(client, sid)
    calls = []
    original = assortment._catalog

    def traced(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(assortment, "_catalog", traced)
    counts = client.get("/assortment/summary").json()
    assert not calls
    full = report(client)
    assert counts["stores"] == counts["watched"] == counts["styles"] == 1
    assert counts["variants"] == full["metrics"]["variants"] == 2
    assert counts["categories"] == full["metrics"]["categories"]
    assert counts["as_of"] == full["as_of"]
    assert report(client, days=7)["metrics"] == full["metrics"]
    assert report(client, dimension="brand", offset=1)["items"] == []
    assert report(client, category="Unmatched")["total"] == 0
    assert len(calls) == 1
    with SessionLocal() as db:
        run = db.query(SourceRun).filter_by(source_id=sid, observed_on=day(2)).one()
        run.completed_at += timedelta(seconds=1)
        db.query(ProductV2).filter_by(source_id=sid).update({"title": "Updated"})
        db.commit()
    assert report(client)["items"][0]["title"] == "Updated"
    assert len(calls) == 2
    watch(client, other)
    assert client.get("/assortment/summary").json()["styles"] == 2
    assert report(client)["total"] == 2
    assert report(client, source_id=sid)["total"] == 1


def test_summary_empty_partial_and_enrichment(client):
    from models import ProductV2
    assert client.get("/assortment/summary").json()["watched"] == 0
    _, sid = observe({"S": "11"}, category=None, partial=(2,))
    watch(client, sid)
    counts = client.get("/assortment/summary").json()
    assert counts["as_of"] == day(1).isoformat()
    assert counts["categories"] == report(client)["metrics"]["categories"] == 0
    with SessionLocal() as db:
        db.query(ProductV2).filter_by(source_id=sid).update({"normalized_category": "Dresses", "enrichment_version": 1})
        db.commit()
    assert client.get("/assortment/summary").json()["categories"] == 1
    assert report(client)["metrics"]["categories"] == 1
