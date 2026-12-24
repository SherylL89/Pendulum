"""Plans, limits and Stripe, with a fake Stripe client. Run as described in test_scraper.py."""

import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import stripe
from fastapi.testclient import TestClient

from test_scraper import clean, schema  # noqa: F401  (fixtures)
import billing
from db import SessionLocal
from models import Source, Tenant, User, Watchlist, WatchlistSource

SECRET = "whsec_test"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "s" * 32)
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.example.com,https://two.example.com")
    for name in ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_PRO"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def signup():
    from main import app
    tenants = []

    def register():
        client = TestClient(app)
        body = {"email": f"bill{time.time_ns()}@example.com", "password": "very long password"}
        user = client.post("/auth/register", json=body).json()
        client.headers["Authorization"] = client.post("/auth/login", json=body).headers["Authorization"]
        client.tenant_id = user["tenant_id"]
        tenants.append(client.tenant_id)
        return client
    yield register
    for tid in tenants:
        with SessionLocal(tenant_id=tid) as db:
            ids = [w.id for w in db.query(Watchlist)]
            db.query(WatchlistSource).filter(WatchlistSource.watchlist_id.in_(ids)).delete()
            db.query(Watchlist).delete()
            db.query(User).update({"digest_unsubscribed": True})
            db.commit()


@pytest.fixture
def fake(monkeypatch):
    """Stripe with one customer per tenant and a mutable list of subscriptions."""
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro")
    client = MagicMock()
    client.subs = []
    client.v1.customers.create.side_effect = lambda p: SimpleNamespace(id="cus_" + p["metadata"]["tenant_id"])
    client.v1.subscriptions.list.side_effect = lambda p: SimpleNamespace(auto_paging_iter=lambda: [
        stripe.StripeObject.construct_from(s, "k") for s in client.subs if s["customer"] == p["customer"]])
    client.v1.checkout.sessions.create.return_value.url = "https://checkout.stripe.com/x"
    client.v1.billing_portal.sessions.create.return_value.url = "https://billing.stripe.com/x"
    monkeypatch.setattr(billing, "stripe_client", lambda: client)
    return client


def tenant(client):
    with SessionLocal(tenant_id=client.tenant_id) as db:
        return db.get(Tenant, client.tenant_id)


def set_plan(client, plan):
    with SessionLocal(tenant_id=client.tenant_id) as db:
        db.get(Tenant, client.tenant_id).plan = plan
        db.commit()


def subscription(client, status="active", price="price_pro", metadata=None, customer=None):
    return {"id": "sub_1", "customer": customer or f"cus_{client.tenant_id}", "status": status,
            "items": {"data": [{"price": {"id": price}}]},
            "metadata": {"tenant_id": str(client.tenant_id)} if metadata is None else metadata}


def send(client, sub, kind="customer.subscription.updated", secret=SECRET):
    body = json.dumps({"type": kind, "data": {"object": sub}})
    now = int(time.time())
    signature = hmac.new(secret.encode(), f"{now}.{body}".encode(), hashlib.sha256).hexdigest()
    return TestClient(client.app).post("/billing/webhook", content=body,
                                       headers={"Stripe-Signature": f"t={now},v1={signature}"})


def stores(*names):
    with SessionLocal() as db:
        db.add_all(Source(canonical_url=f"https://{n}.example", platform="shopify", currency="USD",
                          status="active") for n in names)
        db.commit()


def save(client, names):
    return client.put("/onboarding/competitors", json={"urls": [f"https://{n}.example" for n in names]})


def test_free_tier_without_stripe(signup):
    client = signup()
    assert client.get("/billing/status").json() == {
        "plan": {"id": "free", "name": "Free", "max_sources": 3, "max_members": 2, "digests": ["weekly"]},
        "usage": {"sources": 0, "members": 1}, "can_upgrade": False, "can_manage": False}
    assert tenant(client).stripe_customer_id is None
    for path in ("checkout", "portal", "webhook"):
        assert client.post(f"/billing/{path}").status_code == 503
    assert TestClient(client.app).get("/billing/status").status_code == 401


def test_source_limit(signup):
    client = signup()
    stores(*"abcde")
    assert save(client, "abc").status_code == 200
    refused = save(client, "abcd")
    assert refused.status_code == 402
    assert refused.json()["detail"] == "Your Free plan includes 3 sources. Upgrade to Pro to add more sources."
    assert client.get("/onboarding").json()["urls"] == [f"https://{n}.example" for n in "abc"]
    assert client.get("/billing/status").json()["usage"]["sources"] == 3
    assert save(client, "abd").status_code == 200
    set_plan(client, "pro")
    assert save(client, "abcde").status_code == 200
    set_plan(client, "free")  # over the limit after a downgrade: can shrink, cannot grow
    assert save(client, "abcd").status_code == 200
    assert save(client, "abcde").status_code == 402


def test_watchlist_source_limit(signup, monkeypatch):
    import discovery

    async def trackable(url):
        return discovery.UNSUPPORTED | {"trackable": True, "currency": "GBP"}
    monkeypatch.setattr(discovery, "validate_url", trackable)
    client = signup()
    stores("a")
    first, second = (client.post("/watchlists", json={"name": n}).json()["id"] for n in "12")
    add = lambda wid, name: client.post(f"/watchlists/{wid}/sources", json={"url": f"{name}.example"}).status_code
    assert [add(first, n) for n in "abcd"] == [201, 201, 201, 402]
    with SessionLocal() as db:  # the refused store was not registered for collection
        assert {s.canonical_url: s.currency for s in db.query(Source)} == {
            "https://a.example": "USD", "https://b.example": "GBP", "https://c.example": "GBP"}
    assert add(second, "a") == 201  # already counted
    assert add(second, "a") == 409
    set_plan(client, "pro")
    assert add(first, "d") == 201


def test_member_limit(signup):
    client = signup()
    invite = lambda: client.post("/team/invite", json={"email": f"m{time.time_ns()}@example.com"})
    assert invite().status_code == 200
    pending = client.get("/team").json()[1]["email"]
    assert client.post("/team/invite", json={"email": pending}).status_code == 200  # a resend takes no seat
    refused = invite()
    assert refused.status_code == 402
    assert "Upgrade to Pro to add more team members" in refused.json()["detail"]
    assert len(client.get("/team").json()) == 2
    set_plan(client, "pro")
    assert [invite().status_code for _ in range(9)] == [200] * 8 + [402]
    set_plan(client, "enterprise")
    assert invite().status_code == 200


def test_signup_survives_stripe_errors(signup, fake):
    assert tenant(signup()).stripe_customer_id.startswith("cus_")
    fake.v1.customers.create.side_effect = stripe.APIConnectionError("offline")
    client = signup()
    assert tenant(client).stripe_customer_id is None
    assert client.post("/billing/checkout").status_code == 503


def test_checkout_and_portal(signup, fake):
    client = signup()
    assert client.get("/billing/status").json()["can_upgrade"]
    assert client.post("/billing/checkout", headers={"Origin": "https://two.example.com"}).json() == {
        "url": "https://checkout.stripe.com/x"}
    params = fake.v1.checkout.sessions.create.call_args.args[0]
    assert params["customer"] == f"cus_{client.tenant_id}"
    assert params["success_url"] == "https://two.example.com/settings/billing?checkout=success"
    client.post("/billing/checkout", headers={"Origin": "https://evil.example.com"})
    assert fake.v1.checkout.sessions.create.call_args.args[0]["cancel_url"] == "https://app.example.com/settings/billing"
    # Paid, but the webhook has not arrived: no second subscription.
    fake.subs = [subscription(client)]
    assert client.post("/billing/checkout").status_code == 409
    status = client.get("/billing/status").json()
    assert (status["plan"]["id"], status["can_upgrade"], status["can_manage"]) == ("pro", False, True)
    assert client.post("/billing/portal").json() == {"url": "https://billing.stripe.com/x"}


def test_webhook(signup, fake):
    client = signup()
    paid = subscription(client)
    assert send(client, paid, secret="wrong").status_code == 400
    assert client.post("/billing/webhook", json={}).status_code == 400
    fake.subs = [paid]
    assert send(client, paid).status_code == 200
    assert tenant(client).plan == "pro"
    # The event's own contents are not trusted for state: a late "canceled" changes nothing.
    send(client, subscription(client, "canceled"), "customer.subscription.deleted")
    assert tenant(client).plan == "pro"
    for status, plan in (("past_due", "pro"), ("unpaid", "free"), ("trialing", "pro"), ("incomplete", "free")):
        fake.subs = [subscription(client, status)]
        send(client, fake.subs[0])
        assert tenant(client).plan == plan
    # A replaced price keeps subscribers who bought the old one.
    fake.subs = [subscription(client, price="price_old", metadata={"tenant_id": str(client.tenant_id), "plan": "pro"})]
    send(client, fake.subs[0])
    assert tenant(client).plan == "pro"
    fake.subs = []
    send(client, paid, "customer.subscription.deleted")
    assert tenant(client).plan == "free"
    set_plan(client, "enterprise")
    send(client, paid, "customer.subscription.deleted")
    assert tenant(client).plan == "enterprise"


def test_webhook_finds_the_right_tenant(signup, fake):
    client = signup()
    foreign = subscription(client, customer="cus_other_environment")
    fake.subs = [foreign]
    assert send(client, foreign).status_code == 200
    assert tenant(client).plan == "free"
    manual = subscription(client, metadata={})
    fake.subs = [manual]
    fake.v1.customers.retrieve.return_value.to_dict.return_value = {"metadata": {"tenant_id": str(client.tenant_id)}}
    assert send(client, manual).status_code == 200
    assert tenant(client).plan == "pro"
    fake.v1.subscriptions.list.side_effect = stripe.APIConnectionError("offline")
    assert send(client, manual).status_code == 503


def test_onboarding_discovers_stores_atomically(signup, monkeypatch):
    import discovery

    calls = []

    async def validate(url):
        calls.append(url)
        if url == "https://blocked.example":
            return discovery.UNSUPPORTED | {"reason": "access denied"}
        return {"trackable": True, "currency": "GBP"}

    monkeypatch.setattr(discovery, "validate_url", validate)
    client = signup()
    assert save(client, "abcde").status_code == 402
    assert not calls
    assert save(client, "abca").status_code == 200
    assert save(client, "abc").status_code == 200
    assert sorted(calls) == [f"https://{n}.example" for n in "abc"]
    refused = save(client, ["d", "blocked"])
    assert refused.status_code == 422
    assert "blocked.example" in refused.json()["detail"] and "blocks automated" in refused.json()["detail"]
    assert client.get("/onboarding").json()["urls"] == calls[:3]
    with SessionLocal() as db:
        assert {s.canonical_url: s.currency for s in db.query(Source)} == {
            f"https://{n}.example": "GBP" for n in "abc"}
    set_plan(client, "pro")
    assert save(client, "abcde").status_code == 200
    assert client.get("/billing/status").json()["usage"]["sources"] == 5
