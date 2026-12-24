"""Synthetic local newsletters only. No mailbox, model, network or customer data."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_scraper import clean, schema  # noqa: F401
from test_signals import at, no_watchlists, observe, watch  # noqa: F401
import auth
import campaigns
from db import SessionLocal, get_db
from models import Newsletter, ProductV2, Tenant

OFFER = ("Use code: WINTER20. US only. Members only. Excludes gift cards. "
         "Free shipping on orders over $75. Dec 2–5, 2026. https://shop.test/products/slip")
CALENDAR = "/campaigns?month=2026-12"


@pytest.fixture
def accounts(monkeypatch):
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", '{"https://shop.test":"US"}')
    with SessionLocal() as db:
        tenants = [Tenant(company="Synthetic campaign test") for _ in range(2)]
        db.add_all(tenants)
        db.flush()
        ids = [t.id for t in tenants]
        db.commit()
    return [SimpleNamespace(tenant_id=i) for i in ids]


def client(account):
    app = FastAPI()
    app.include_router(campaigns.router)

    def scoped():
        with SessionLocal(tenant_id=account.tenant_id) as db:
            yield db

    app.dependency_overrides[auth.current_tenant] = lambda: account.tenant_id
    app.dependency_overrides[get_db] = scoped
    return TestClient(app)


def mail(account, n=3, subject="20% off dresses", body=OFFER, brand="Synthetic Shop"):
    with SessionLocal(tenant_id=account.tenant_id) as db:
        message = Newsletter(subject=subject, body=body, brand=brand, kind="Others",
                             received_at=at(n).replace(tzinfo=None))
        db.add(message)
        db.commit()
        return message.id


def test_calendar_evidence_and_scope(accounts):
    a, b = accounts
    api = client(a)
    assert api.get(CALENDAR).json()["items"] == []
    assert api.get("/campaigns?month=2026-13").status_code == 422
    first = mail(a)
    mail(a, 4, "Reminder! 20% off dresses")
    mail(a, 10)
    mail(a, 11, body=OFFER.replace("WINTER20", "OTHER20"))
    mail(a, 32)
    mail(a, 8, "Studio tour", "Meet our team")
    secret = mail(b, brand="Private sender")
    assert api.get(f"/campaigns/{secret}").status_code == 404
    result = api.get(CALENDAR).json()
    assert result["days"] == 31
    assert result["senders"] == [{"brand": "Synthetic Shop", "messages": 5,
                                  "promotional": 4, "campaigns": 3}]
    group = result["items"][-1]
    assert group["day"] == "2026-12-03" and len(group["messages"]) == 2
    detail = api.get(f"/campaigns/{first}").json()
    assert detail["body"] == OFFER
    assert group["terms"] == detail["terms"] == {
        "codes": ["WINTER20"], "discounts": ["20% off"], "categories": ["dresses"],
        "markets": ["US"], "membership": ["Members only"], "exclusions": ["Excludes gift cards"],
        "windows": ["Dec 2–5, 2026"], "shipping": ["Free shipping on orders over $75"], "sitewide": []}
    with SessionLocal(tenant_id=a.tenant_id) as db:
        assert db.get(Newsletter, first).read == 0


def test_ambiguous_synthetic_copy():
    result = campaigns.extract(Newsletter(subject="Up to 40% off sitewide",
        body="Extra $10 off tops. No code needed. Join us today.", kind="Sales Promotions"))
    assert result["terms"]["discounts"] == ["Up to 40% off", "Extra $10 off"]
    assert result["terms"]["sitewide"] == ["sitewide"]
    assert not result["terms"]["codes"] and not result["terms"]["markets"]
    assert len(result["warnings"]) >= 3


def test_only_exact_watched_price_evidence(accounts, monkeypatch):
    a, b = accounts
    pid, sid = observe({"S": ["1@100", "1@100/180", "1@100", "1@100", "1@80", "1@60"],
                        "L": ["0@100", "1@50", "1@0", "1@90", "-", "-"]})
    with SessionLocal() as db:
        db.get(ProductV2, pid).handle = "slip"
        db.commit()
    watch(b, sid)
    watch(a, sid, active=False)
    api = client(a)
    path = f"/campaigns/{mail(a)}"
    assert api.get(path).json()["prices"]["state"] == "link"
    watch(a, sid)
    prices = api.get(path).json()["prices"]
    assert prices["comparisons"] == 4
    change, = prices["changes"]
    assert change["id"] == pid and change["size"] == "S"
    assert (change["old"], change["new"]) == ("100.00", "80.00")
    assert (change["start"], change["end"]) == ("2026-12-04", "2026-12-05")
    for body in (OFFER.replace("shop.test", "shop.test.fake"), OFFER.replace("slip", "other"),
                 OFFER.replace("https://", "https://redirect.test/?url=https://"),
                 OFFER.replace("US only", "UK only"), OFFER.replace("US only", "USD"),
                 OFFER.replace("US only", "US only. Canada only")):
        assert not api.get(f"/campaigns/{mail(a, body=body)}").json()["prices"]["changes"]
    monkeypatch.delenv("PENDULUM_SOURCE_MARKETS")
    assert not api.get(path).json()["prices"]["changes"]


def test_partial_or_missing_dates_are_not_comparable(accounts):
    a, _ = accounts
    pid, sid = observe({"S": ["1@100", "1@80", "1@70", "-", "1@50"]}, partial=(2,))
    watch(a, sid)
    with SessionLocal() as db:
        db.get(ProductV2, pid).handle = "slip"
        db.commit()
    assert client(a).get(f"/campaigns/{mail(a)}").json()["prices"]["state"] == "history"


def test_reused_product_handle_is_ambiguous(accounts):
    a, _ = accounts
    for title in ("Synthetic dress", "Synthetic relist"):
        pid, sid = observe({"S": ["1@100", "1@75"]}, title=title)
        with SessionLocal() as db:
            db.get(ProductV2, pid).handle = "slip"
            db.commit()
    watch(a, sid)
    assert client(a).get(f"/campaigns/{mail(a)}").json()["prices"]["state"] == "link"
