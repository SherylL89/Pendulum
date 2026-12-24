"""Deterministic weekly evidence and panel bounds, no connected services."""
from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi.testclient import TestClient

from test_scraper import clean, schema  # noqa: F401
from test_signals import day, no_watchlists, observe, watch  # noqa: F401
from db import SessionLocal
from models import ProductV2, Source, SourceRun, User, VariantSnapshot
import buyer_brief

URL = "https://www.dissh.com"
PATH = "/reports/buyer-brief"


@pytest.fixture(autouse=True)
def local(monkeypatch):
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", json.dumps({URL: "US", "https://shop.test": "US"}))
    monkeypatch.setenv("LLM_DAILY_SPEND_CAP_USD", "0")
    for key in ("ANTHROPIC_API_KEY", "STRIPE_SECRET_KEY", "OPENAI_API_KEY", "VOYAGE_API_KEY"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def clients(local):
    """Use dedicated accounts outside the shared digest delivery population."""
    from main import app

    accounts = []
    for name in ("brief-a", "brief-b"):
        client = TestClient(app)
        body = {"email": f"{name}@example.com", "password": "very long password"}
        assert client.post("/auth/register", json=body).status_code in (201, 409)
        login = client.post("/auth/login", json=body)
        client.headers["Authorization"] = login.headers["Authorization"]
        client.tenant_id = login.json()["tenant_id"]
        with SessionLocal(tenant_id=client.tenant_id) as db:
            db.get(User, login.json()["id"]).digest_unsubscribed = True
            db.commit()
        accounts.append(client)
    return accounts


def test_weekly_evidence_is_variant_exact_and_scoped(clients):
    a, b = clients
    pid, sid = observe({("M", "Black"): ["1@123.45"] * 7 + ["1@98.76/150"],
                        ("M", "White"): ["0@12"] * 8, "L": ["1@120"] * 7 + ["1@105"]}, url=URL)
    _, other = observe({"S": ["1@200"] * 7 + ["1@10"]}, title="Private sentinel")
    watch(a, sid)
    watch(a, other, active=False)
    watch(b, other)
    with SessionLocal() as db:
        db.get(ProductV2, pid).handle = "slip-dress"
        db.commit()
    assert TestClient(a.app).get(PATH).status_code == 401
    result = a.get(PATH).json()
    assert result["state"] == "review" and result["weekly_drops"] == 1
    assert result["stores"][0]["excluded_variants"] == 1
    item, = result["items"]
    assert item["excluded_variants"] == 1
    assert item["product_id"] == pid and item["url"] == URL + "/products/slip-dress"
    assert item["size"] == "M" and item["color"] == "Black" and item["drop_pct"] == "20.00"
    assert item["weekly"] and item["days"] == 7 and len(item["path"]) == 8
    with SessionLocal() as db:
        for i, point in enumerate(item["path"], 1):
            snap = db.get(VariantSnapshot, point["snapshot_id"])
            assert snap.variant_id == item["variant_id"] and snap.run_id == point["run_id"]
            assert point["price"] == str(snap.price) and snap.available == point["available"]
            assert point["date"] == str(day(i)) == str(snap.observed_on)
            assert point["compare_at"] == (str(snap.compare_at_price) if snap.compare_at_price else None)
    assert "Private sentinel" not in a.get(PATH + "?panel=watched").text
    assert not b.get(PATH).json()["items"]
    assert b.get(PATH + "?panel=watched").json()["items"][0]["title"] == "Private sentinel"


@pytest.mark.parametrize("gap", ["partial", "missing", "sold", "invalid"])
def test_no_weekly_claim_across_a_gap(clients, gap):
    a, _ = clients
    states = ["1@100"] * 7 + ["1@72"]
    states[4] = {"sold": "0@90", "invalid": "1@0"}.get(gap, "1@100")
    _, sid = observe({"S": states}, url=URL, partial=(5,) if gap == "partial" else (),
                     missing_runs=(5,) if gap == "missing" else ())
    watch(a, sid)
    data = a.get(PATH).json()
    assert data["state"] == "short_history" and data["weekly_drops"] == 0
    item, = data["items"]
    assert not item["weekly"] and item["days"] == 2 and item["path"][0]["date"] == str(day(6))


def test_abstention_and_unchanged_offer(clients, monkeypatch):
    a, _ = clients
    _, sid = observe({"S": ["1@100"]*7 + ["1@100/250"]}, url=URL)
    watch(a, sid)
    data = a.get(PATH).json()
    assert data["state"] == "no_action" and not data["items"]
    for code, expected in [(None, "Unverified market"), ("CA", "Outside US/USD panel")]:
        monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", json.dumps({URL: code}))
        data = a.get(PATH).json()
        assert data["stores"][0]["status"] == expected and not data["items"]
    with SessionLocal() as db:
        db.query(SourceRun).update({"completed_at": datetime.now(timezone.utc)-timedelta(hours=27)})
        db.commit()
    assert a.get(PATH).json()["stores"][0]["status"] == "Stale observation"


def test_late_winner_and_explicit_cap(clients):
    a, _ = clients
    for i in range(30):
        _, sid = observe({"S": ["1@100"]*7 + [f"1@{99-i}"]}, url=URL, title=f"Style {i}")
    watch(a, sid)
    data = a.get(PATH).json()
    assert [i["title"] for i in data["items"]] == [f"Style {n}" for n in range(29, 24, -1)]
    assert data["omitted"] == 25 and data["weekly_drops"] == 30


def test_no_price_substitution_or_evidence_drift(clients, monkeypatch):
    a, _ = clients
    _, sid = observe({"S": ["1@150"]*7 + ["0@100"], "M": ["-"]*7 + ["1@80"]}, url=URL)
    watch(a, sid)
    assert a.get(PATH).json()["state"] == "insufficient_history"
    observe({"M": ["1@100"]*7 + ["1@80"]}, title="Changed", url=URL)
    original = buyer_brief._items

    def replace_price(db, paths, runs, stores):
        db.query(VariantSnapshot).filter_by(id=paths[0][-1].snapshot_id).update({"price": 79})
        return original(db, paths, runs, stores)

    monkeypatch.setattr(buyer_brief, "_items", replace_price)
    result = a.get(PATH).json()
    assert result["state"] == "evidence_changed" and result["items"] == []


def test_equal_panels_source_boundary_and_late_event(clients, monkeypatch, request):
    from models import Tenant
    import billing

    pro, enterprise = clients
    urls = [f"https://sandbox{i}.test" for i in range(1, 51)]
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", json.dumps(dict.fromkeys(urls, "US")))
    with SessionLocal() as db:
        db.add_all(Source(canonical_url=url, platform="shopify", currency="USD") for url in urls)
        db.commit()
    for i in (0, 49):
        observe({"S": ["1@100"]*7 + ["1@40" if i else "1@90"]}, url=urls[i], title=f"Store {i+1}")

    def attach(client, url, status=201):
        response = client.post(client.list_path, json={"url": url})
        assert response.status_code == status, response.text

    def set_plan(tid, plan):
        with SessionLocal(tenant_id=tid) as db:
            tenant = db.get(Tenant, tid)
            previous = tenant.plan
            tenant.plan = plan
            db.commit()
            return previous

    for client, plan in ((pro, "pro"), (enterprise, "enterprise")):
        old = set_plan(client.tenant_id, plan)
        request.addfinalizer(lambda tid=client.tenant_id, previous=old: set_plan(tid, previous))
        wid = client.post("/watchlists", json={"name": plan}).json()["id"]
        client.list_path = f"/watchlists/{wid}/sources"
        for url in urls[:20]:
            attach(client, url)
    path = PATH + "?panel=watched"
    assert pro.get(path).json() == enterprise.get(path).json()
    attach(pro, urls[20], 402)
    for url in urls[20:]:
        attach(enterprise, url)
    for client, count in ((pro, 20), (enterprise, 50)):
        with SessionLocal(tenant_id=client.tenant_id) as db:
            assert billing.usage(db, client.tenant_id)["sources"] == count
    assert "Store 50" not in pro.get(path).text
    data = enterprise.get(path).json()
    assert len(data["stores"]) == 50 and data["items"][0]["title"] == "Store 50"
