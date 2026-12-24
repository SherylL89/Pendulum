"""Team and watchlist management. Run as described in test_scraper.py."""

import asyncio
import re
import socket
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlsplit
from uuid import uuid4

from curl_cffi import CurlOpt
from curl_cffi.requests import AsyncSession, Session
from curl_cffi.requests.exceptions import ConnectionError
import pytest
from fastapi.testclient import TestClient

from test_scraper import DAY1, Store, clean, product, response_for, run, schema  # noqa: F401  (fixtures)
from test_signals import no_watchlists  # noqa: F401

import digest_email
import discovery
import scraper
from db import SessionLocal
from models import Preference, Source, Tenant

PASSWORD = "very long password"


def login(email):
    from main import app
    client = TestClient(app)
    r = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["Authorization"] = r.headers["Authorization"]
    client.id, client.tenant_id, client.email = r.json()["id"], r.json()["tenant_id"], email
    return client


def signup():
    from main import app
    email = f"{uuid4().hex}@example.com"
    r = TestClient(app).post("/auth/register", json={"email": email, "password": PASSWORD, "company": "<Acme>"})
    assert r.status_code == 201 and r.json()["role"] == "admin"
    return login(email)


@pytest.fixture
def mail(monkeypatch):
    for key, value in dict(FROM_EMAIL="a@example.com", SMTP_HOST="smtp.example.com",
                           PUBLIC_WEB_URL="https://app.example.com/").items():
        monkeypatch.setenv(key, value)
    smtp = MagicMock()
    monkeypatch.setattr(digest_email.smtplib, "SMTP", smtp)
    return smtp.return_value.__enter__.return_value.send_message


def invited(admin, mail, email=None):
    """Invite, then accept through the emailed link."""
    email = email or f"{uuid4().hex}@example.com"
    r = admin.post("/team/invite", json={"email": email})
    assert r.status_code == 200 and r.json()["email_sent"], r.text
    html = mail.call_args.args[0].get_content()
    assert "&lt;Acme&gt;" in html
    token = re.search(r'https://app\.example\.com/invite#token=([^"]+)"', html)[1]
    accepted = {"token": token, "password": PASSWORD}
    from main import app
    assert TestClient(app).post("/team/accept", json=accepted).status_code == 200
    assert TestClient(app).post("/team/accept", json=accepted).status_code == 400  # works once
    assert TestClient(app).get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    return login(email)


def roles(client):
    return {m["id"]: m["role"] for m in client.get("/team").json()}


def test_invite_and_duplicates(mail):
    a, b = signup(), signup()
    email = f"{uuid4().hex}@example.com"
    first = a.post("/team/invite", json={"email": email.upper()}).json()
    assert a.post("/team/invite", json={"email": email}).json() == first  # not accepted yet: sent again
    assert mail.call_count == 2
    assert [m["pending"] for m in a.get("/team").json()] == [False, True]
    member = invited(a, mail, email)
    assert (member.id, member.tenant_id) == (first["id"], a.tenant_id)
    assert a.post("/team/invite", json={"email": email}).status_code == 409
    assert b.post("/team/invite", json={"email": email}).status_code == 409
    assert a.post("/team/invite", json={"email": "nonsense"}).status_code == 422
    assert set(roles(b)) == {b.id}


def test_invite_survives_missing_smtp(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    r = signup().post("/team/invite", json={"email": f"{uuid4().hex}@example.com"})
    assert r.status_code == 200 and r.json()["email_sent"] is False


def test_roles_and_removal(mail):
    a, other = signup(), signup()
    with SessionLocal(tenant_id=a.tenant_id) as db:
        db.get(Tenant, a.tenant_id).plan = "pro"
        db.commit()
    m = invited(a, mail)
    for client in (m, other):  # a member, and another team's admin
        expected = 403 if client is m else 404
        assert client.put(f"/team/{a.id}/role", json={"role": "viewer"}).status_code == expected
        assert client.delete(f"/team/{a.id}").status_code == expected
    assert a.put(f"/team/{m.id}/role", json={"role": "owner"}).status_code == 422
    # The last admin stays, and someone who has not accepted does not count as one.
    pending = a.post("/team/invite", json={"email": f"{uuid4().hex}@example.com"}).json()["id"]
    assert a.put(f"/team/{pending}/role", json={"role": "admin"}).status_code == 200
    assert a.put(f"/team/{a.id}/role", json={"role": "member"}).status_code == 409
    assert a.delete(f"/team/{a.id}").status_code == 409
    assert a.put(f"/team/{m.id}/role", json={"role": "admin"}).status_code == 200
    assert a.put(f"/team/{a.id}/role", json={"role": "member"}).status_code == 200
    assert a.delete(f"/team/{m.id}").status_code == 403
    assert m.put(f"/team/{a.id}/role", json={"role": "admin"}).status_code == 200

    cid = m.post("/collections", json={"name": "Kept"}).json()["id"]
    a.post(f"/collections/{cid}/share", json={"user_ids": [m.id, a.id]})
    with SessionLocal(tenant_id=a.tenant_id) as db:
        db.add(Preference(user_id=m.id))
        db.commit()
    assert a.delete(f"/team/{m.id}").status_code == 200
    assert m.get("/auth/me").status_code == 401
    assert set(roles(a)) == {a.id, pending}
    collection, = a.get("/collections").json()
    assert (collection["name"], collection["shared_with"]) == ("Kept", [a.id])


def shops(monkeypatch, store):
    """Every host is this store to the validator."""
    async def respond(client, url, *, content_callback, **kwargs):
        if isinstance(store, Exception):
            raise store
        response = store(SimpleNamespace(url=urlsplit(url), params={}, headers=client.headers))
        content_callback(response.content)
        return response

    monkeypatch.setattr(discovery, "_public_ip", AsyncMock(return_value="1.1.1.1"))
    monkeypatch.setattr(AsyncSession, "get", respond)


def test_add_collect_and_remove_a_store(monkeypatch, run):
    a, b = signup(), signup()
    wid = a.post("/watchlists", json={"name": " Rivals "}).json()["id"]
    path = f"/watchlists/{wid}/sources"
    shops(monkeypatch, Store([product(1)]))
    assert b.post(path, json={"url": "shop.test"}).status_code == 404
    added = a.post(path, json={"url": "Shop.test/products.json?page=2"})
    assert added.status_code == 201, added.text
    source = added.json()
    assert (source["url"], source["last_run"], source["overdue"]) == ("https://shop.test", None, False)
    assert a.post(path, json={"url": "https://shop.test/"}).status_code == 409
    with SessionLocal() as db:
        assert db.query(Source).one().currency == "GBP"

    # The daily collection picks the store up without any configuration.
    shop = Store([product(1)])
    run({"configured.test": Store([product(2)]), "shop.test": shop})
    monkeypatch.setattr(scraper, "SOURCES", [])
    monkeypatch.setattr(scraper, "_now", lambda: DAY1 + timedelta(days=1))
    assert [s["url"] for s in scraper.snapshot()["sources"]] == [
        "https://shop.test/products.json", "https://configured.test/products.json"]

    status = a.get(f"/sources/{source['id']}/status").json()
    assert status["last_run"]["status"] == "success" and status["last_success"]
    listed, = a.get("/watchlists").json()
    assert (listed["name"], listed["sources"]) == ("Rivals", [status])
    assert b.get("/watchlists").json() == []
    assert b.get(f"/sources/{source['id']}/status").status_code == 404
    assert b.delete(f"{path}/{source['id']}").status_code == 404

    a.put("/onboarding/competitors", json={"urls": ["https://shop.test"]})
    assert a.delete(f"{path}/{source['id']}").status_code == 200
    assert a.delete(f"{path}/{source['id']}").status_code == 404
    assert a.get("/watchlists").json()[0]["sources"] == []
    assert a.get("/onboarding").json()["urls"] == []


@pytest.mark.parametrize("store,reason", [
    (Store(response_for(404)), "Shopify"),
    (Store(response_for(200, text="<html>")), "Shopify"),
    (Store(response_for(403)), "blocks"),
    (Store(response_for(429)), "reach"),
    (Store([]), "no public products"),
    (Store([product(1)], robots="User-agent: *\nDisallow: /products.json"), "allow"),
    (Store([product(1)], robots="User-agent: *\nCrawl-delay: 9999"), "allow"),
    (Store(response_for(503)), "reach"),
    (ConnectionError("down"), "reach"),
])
def test_untrackable_stores(monkeypatch, store, reason):
    a = signup()
    wid = a.post("/watchlists", json={"name": "W"}).json()["id"]
    shops(monkeypatch, store)
    r = a.post(f"/watchlists/{wid}/sources", json={"url": "https://shop.test"})
    assert r.status_code == 422 and reason in r.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Source).count() == 0


@pytest.mark.parametrize("url", ["nonsense url", "ftp://shop.test", "https://u:p@shop.test", "https://shop.test:22"])
def test_invalid_urls(url):
    a = signup()
    wid = a.post("/watchlists", json={"name": "W"}).json()["id"]
    r = a.post(f"/watchlists/{wid}/sources", json={"url": url})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"])
def test_never_connects_to_private_addresses(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 0))])
    with scraper._new_client() as client, pytest.raises(scraper.ForbiddenAddress):
        client.get("https://store.example")
    monkeypatch.setattr(discovery, "_get", AsyncMock(side_effect=AssertionError))
    assert asyncio.run(discovery.validate_url("https://store.example")) == discovery.UNSUPPORTED


@pytest.mark.parametrize("url,identity", [
    ("Shop.test/products/dress?x=1", "https://shop.test"),
    ("https://shop.test/products.json", "https://shop.test"),
    (" https://shop.test/en-gb/collections/new/products/dress ", "https://shop.test/en-gb/collections/new"),
    ("https://shop.test/collections/new/products.json", "https://shop.test/collections/new"),
    ("https://shop.test/collections/..", "https://shop.test"),
])
def test_any_page_identifies_the_store(monkeypatch, url, identity):
    assert discovery.store_url(url) == identity
    store = Store([product(1)])
    shops(monkeypatch, store)
    assert asyncio.run(discovery.validate_url(url))["trackable"]
    assert store.requests[1].url.path == identity.removeprefix("https://shop.test") + "/products.json"


def test_connects_to_the_address_it_checked(monkeypatch):
    seen = []

    def respond(client, url, **kwargs):
        assert client.impersonate == "chrome" and not client.allow_redirects
        seen.append((url, client.curl_options[CurlOpt.RESOLVE]))
        response = response_for(302, headers={"location": "/next"}) if len(seen) == 1 else response_for(200)
        response.url = url
        return response

    monkeypatch.setattr(Session, "get", respond)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 0))])
    with scraper._new_client() as client:
        assert str(client.get("https://store.example").url) == "https://store.example/next"
    assert seen == [("https://store.example" + path, ["store.example:443:8.8.8.8"])
                    for path in ("", "/next")]


def test_redirect_to_private_address_is_blocked(monkeypatch):
    def resolve(host, *args, **kwargs):
        address = "8.8.8.8" if host == "store.example" else "127.0.0.1"
        return [(0, 0, 0, "", (address, 0))]

    def redirect(client, url, **kwargs):
        assert url == "https://store.example"
        response = response_for(302, headers={"location": "https://internal.example/"})
        response.url = url
        return response

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(Session, "get", redirect)
    with scraper._new_client() as client, pytest.raises(scraper.ForbiddenAddress):
        client.get("https://store.example")


def test_viewers_only_read(mail):
    a = signup()
    v = invited(a, mail)
    a.put(f"/team/{v.id}/role", json={"role": "viewer"})
    assert v.get("/watchlists").status_code == v.get("/team").status_code == 200
    assert v.post("/watchlists", json={"name": "W"}).status_code == 403
    assert v.post("/team/invite", json={"email": "x@example.com"}).status_code == 403


def test_renaming_the_company_keeps_setup_finished():
    a = signup()
    a.put("/onboarding/company", json={"company": "A"})
    a.put("/onboarding/competitors", json={"urls": []})
    a.put("/onboarding/categories", json={"categories": ["Tops"]})
    a.put("/onboarding/complete")
    a.put("/onboarding/company", json={"company": "B"})
    assert (a.get("/onboarding").json()["company"], a.get("/onboarding").json()["step"]) == ("B", 5)


def test_manual_refresh_scoped_and_repeat_safe(monkeypatch):
    a, b = signup(), signup()
    path = "/watchlists/refresh"
    assert a.post(path).status_code == 422
    shops(monkeypatch, Store([product(1)]))
    for client, host in ((a, "shop.test"), (b, "other.test")):
        assert client.put("/onboarding/competitors", json={"urls": [f"https://{host}"]}).status_code == 200
    fetched = []

    def fetch(url, want_currency):
        import json
        fetched.append(url)
        return scraper.Feed(products=[product(1)], pages=[json.dumps({"products": [product(1)]}).encode()], complete=True)

    monkeypatch.setattr(scraper, "fetch_feed", fetch)
    started = a.post(path)
    assert started.status_code == 202 and started.json()["status"] == "running"
    job = a.get(path).json()
    assert job["status"] == "success" and job["products"] == 1
    assert a.get("/dashboard").json()["stats"]["all_items"] == 1
    assert b.get(path).json() == {"status": "idle"}
    assert b.get("/dashboard").json()["stats"]["all_items"] == 0
    assert a.post(path).status_code == 429
    assert fetched == ["https://shop.test"]


def test_manual_refresh_partial_and_duplicate(monkeypatch):
    a = signup()
    shops(monkeypatch, Store([product(1)]))
    urls = ["https://shop.test", "https://bad.test"]
    assert a.put("/onboarding/competitors", json={"urls": urls}).status_code == 200
    path = "/watchlists/refresh"
    calls = []

    def collect(cfg):
        calls.append(cfg["url"])
        assert a.post(path).json()["status"] == "running"
        if "bad.test" in cfg["url"]:
            raise RuntimeError("unavailable")
        return {"complete": True, "items": 2}

    monkeypatch.setattr(scraper, "_collect", collect)
    assert a.post(path).status_code == 202
    job = a.get(path).json()
    assert job["status"] == "partial" and job["done"] == len(calls) == 2
    assert job["incomplete"] == ["https://bad.test"] and job["products"] == 2
