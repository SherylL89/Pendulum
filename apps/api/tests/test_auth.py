"""Run from apps/api with python -m unittest discover -s tests."""

import os
import tempfile
import unittest
from unittest.mock import patch

import jwt
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text


class AuthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {
            "DATABASE_URL": f"sqlite:///{tmp.name}/test.db", "JWT_SECRET": "s" * 32,
            "ALLOWED_ORIGINS": "https://client.example.org", "ENABLE_SCHEDULER": "0",
            "ANTHROPIC_API_KEY": "", "VECTOR_DATABASE_URL": "",
        })
        env.start()
        cls.addClassCleanup(env.stop)
        # Other suites import the collector (and db) during pytest collection.
        # Bind auth to its own database even when those imports came first.
        import auth
        import db
        cls.engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
        cls.addClassCleanup(cls.engine.dispose)
        cls.addClassCleanup(db._sessions.configure, bind=db.engine)
        db._sessions.configure(bind=cls.engine)
        for module in (db, auth):
            override = patch.object(module, "engine", cls.engine)
            override.start()
            cls.addClassCleanup(override.stop)
        command.upgrade(Config("alembic.ini"), "head")
        from main import app
        # Earlier suites may have built the ASGI middleware before the test
        # origins above were set. Rebuild only for this suite and restore it.
        from fastapi.middleware.cors import CORSMiddleware
        cors = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
        origins = patch.dict(cors.kwargs, allow_origins=auth.allowed_origins())
        origins.start()
        cls.addClassCleanup(origins.stop)
        middleware = patch.object(app, "middleware_stack", None)
        middleware.start()
        cls.addClassCleanup(middleware.stop)
        cls.a, cls.b = TestClient(app), TestClient(app)
        cls.public = TestClient(app)
        for client, name in ((cls.a, "alice"), (cls.b, "bob")):
            credentials = {"email": f"{name}@example.com", "password": "very long password"}
            registered = client.post("/auth/register", json={**credentials, "company": name.title()})
            assert registered.status_code == 201
            logged_in = client.post("/auth/login", json=credentials)
            assert logged_in.json() == registered.json()
            assert set(logged_in.json()) == {"id", "name", "tenant_id", "role", "email"}
            client.headers["Authorization"] = logged_in.headers["Authorization"]

    def test_setup(self):
        self.assertEqual(self.a.get("/onboarding").json()["company"], "Alice")
        with self.engine.begin() as conn:
            conn.execute(text("INSERT INTO sources (canonical_url, platform, currency) "
                              "VALUES ('https://shop.example', 'shopify', 'USD')"))
        self.assertEqual(self.a.put("/onboarding/company", json={"company": "ABC"}).status_code, 200)
        path = "/onboarding/competitors"
        body = {"urls": ["https://shop.example/products.json"]}
        for _ in range(2):
            self.assertEqual(self.a.put(path, json=body).status_code, 200)
        with patch("discovery.validate_url", return_value={"trackable": False, "reason": "not supported"}):
            self.assertEqual(self.a.put(path, json={"urls": ["https://other.example"]}).status_code, 422)
        self.assertEqual(self.a.put("/onboarding/categories", json={"categories": ["Tops"]}).status_code, 200)
        self.assertEqual(self.a.put("/onboarding/complete").status_code, 200)
        self.assertEqual(self.a.get("/onboarding").json(), {
            "company": "ABC", "step": 5, "urls": ["https://shop.example"], "categories": ["Tops"]})
        self.assertEqual(self.b.get("/onboarding").json(), {
            "company": "Bob", "step": 1, "urls": [], "categories": []})
        self.assertEqual(self.a.get("/dashboard").json()["preference"]["categories"], ["Tops"])
        self.assertEqual(self.b.get("/dashboard").json()["preference"]["categories"], [])
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalar(text("SELECT count(*) FROM watchlist_sources")), 1)

    def test_public_and_session(self):
        for path in ("/health", "/docs", "/openapi.json"):
            self.assertEqual(self.public.get(path).status_code, 200)
        for path in ("/auth/me", "/products", "/team", "/health/db"):
            self.assertEqual(self.public.get(path, headers={"X-Admin-Secret": "old"}).status_code, 401)
        token = self.a.headers["Authorization"].split()[1]
        claims = jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"])
        self.assertEqual(claims["exp"] - claims["iat"], 604800)
        expired = jwt.encode(dict(claims, exp=1), os.environ["JWT_SECRET"], algorithm="HS256")
        for invalid in (expired, token + "x"):
            self.assertEqual(self.public.get("/auth/me", headers={
                "Authorization": "Bearer " + invalid}).status_code, 401)

    def test_validation(self):
        for pw in ("short", "é" * 37, " " * 12):
            r = self.public.post("/auth/register", json={"email": "abc@example.com", "password": pw})
            self.assertEqual(r.status_code, 422)
            self.assertNotIn(pw, r.text)
        data = {"email": "ALICE@example.com", "password": "very wrong password"}
        self.assertEqual(self.public.post("/auth/login", json=data).status_code, 401)
        self.assertEqual(self.public.post("/auth/register", json=data).status_code, 409)
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalar(text("SELECT count(*) FROM tenants")), 3)
            self.assertTrue(conn.scalar(text("SELECT password_hash FROM users LIMIT 1")).startswith("$2"))

    def test_isolation(self):
        self.assertNotEqual(self.a.get("/auth/me").json()["tenant_id"],
                            self.b.get("/auth/me").json()["tenant_id"])
        self.assertEqual([u["name"] for u in self.a.get("/team").json()], ["alice"])
        cid = self.a.post("/collections", json={"name": "A"}).json()["id"]
        self.assertEqual(self.b.get("/collections").json(), [])
        self.assertEqual(self.b.post(f"/collections/{cid}/rename", json={"name": "B"}).status_code, 404)
        self.assertEqual(self.a.get("/collections").json()[0]["name"], "A")
        nid = self.a.post("/newsletters/ingest", json={"subject": "Private"}).json()["id"]
        self.assertEqual(self.b.get("/newsletters/unread-count").json()["count"], 0)
        self.assertEqual(self.b.get(f"/newsletters/{nid}/pdf").status_code, 404)
        self.assertEqual(self.b.post(f"/newsletters/{nid}/read").status_code, 404)

    def test_live_role(self):
        # Signups administer their team, not the platform.
        self.assertEqual(self.b.get("/auth/me").json()["role"], "admin")
        self.assertFalse(self.b.get("/auth/me").json()["operator"])
        self.assertEqual(self.b.post("/admin/snapshot").status_code, 403)
        operator = patch.dict(os.environ, {"OPERATOR_TENANT_ID": str(self.b.get("/auth/me").json()["tenant_id"])})
        operator.start()
        self.addCleanup(operator.stop)
        self.assertEqual(self.a.get("/health/db").status_code, 403)
        for role, expected in (("viewer", 403), ("admin", 200), ("member", 403)):
            with self.engine.begin() as conn:
                conn.execute(text("UPDATE users SET role=:role WHERE name='bob'"), {"role": role})
            self.assertEqual(self.b.get("/health/db").status_code, expected)
            self.assertEqual(self.b.get("/auth/me").json()["role"], role)
            if role == "viewer":
                self.assertEqual(self.b.post("/collections", json={"name": "x"}).status_code, 403)

    def test_cors(self):
        for origin, status in (("https://client.example.org", 200), ("https://other.example.org", 400)):
            r = self.public.options("/team", headers={"Origin": origin,
                "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "Authorization"})
            self.assertEqual(r.status_code, status)

    def test_shopify_install_sync_and_disconnect(self):
        import hmac
        from urllib.parse import parse_qs, urlencode, urlsplit

        import httpx
        from cryptography.fernet import Fernet

        import sales_sync
        from db import SessionLocal
        from models import OwnSale
        from shopify_oauth import SCOPES

        key = Fernet.generate_key()
        env = patch.dict(os.environ, SHOPIFY_CLIENT_ID="client", SHOPIFY_CLIENT_SECRET="secret",
                         PUBLIC_API_URL="http://testserver", ENCRYPTION_KEY=key.decode())
        env.start()
        self.addCleanup(env.stop)
        shop = "private.myshopify.com"
        self.assertEqual(self.a.get("/store/connect?shop=" + shop + "@evil.org").status_code, 400)
        start = self.a.get("/store/connect?shop=" + shop, follow_redirects=False)
        self.assertEqual(start.status_code, 302)
        target = urlsplit(start.headers["location"])
        self.assertEqual(target.hostname, shop)
        params = dict(shop=shop, code="once", state=parse_qs(target.query)["state"][0])
        self.assertEqual(self.a.get("/store/callback", params=params).status_code, 400)
        params["hmac"] = hmac.digest(b"secret", urlencode(sorted(params.items())).encode(), "sha256").hex()
        self.assertEqual(self.b.get("/store/callback", params=params).status_code, 400)
        with patch("shopify_oauth.httpx.post") as exchange:
            exchange.return_value.raise_for_status.return_value.json.return_value = {
                "access_token": "private-token", "scope": SCOPES}
            self.assertEqual(self.a.get("/store/callback", params=params, follow_redirects=False).status_code, 303)
        self.assertEqual(self.b.get("/store/status").json(), {"connected": False})
        self.assertEqual(self.b.get("/calibration/results").status_code, 404)
        self.assertNotIn("token", self.a.get("/store/status").text)
        with self.engine.connect() as conn:
            encrypted = conn.scalar(text("SELECT access_token_encrypted FROM connected_stores"))
            self.assertNotIn(b"private-token", encrypted)
            self.assertEqual(Fernet(key).decrypt(encrypted), b"private-token")

        requests = []

        def send(request):
            self.assertEqual(request.url.host, shop)
            self.assertEqual(request.headers["X-Shopify-Access-Token"], "private-token")
            if request.url.path.endswith("shop.json"):
                return httpx.Response(200, json={"shop": {"domain": shop}})
            requests.append(request)
            if "page_info" in request.url.params:
                return httpx.Response(200, json={"orders": []})
            order = {"created_at": "2026-12-01T19:00:00-05:00", "line_items": [
                dict(product_id=32, variant_id=66, id=123, quantity=2, price="8.25", total_discount="1.50")]}
            return httpx.Response(200, json={"orders": [order]}, headers={
                "Link": '<https://other.example/orders.json?page_info=abc>; rel="next"'})

        client = httpx.Client
        tid = self.a.get("/auth/me").json()["tenant_id"]
        with patch("sales_sync.httpx.Client", lambda **kw: client(transport=httpx.MockTransport(send), **kw)):
            self.assertEqual(sales_sync.sync_all()["synced"], 1)
            sales_sync.sync_store(tid)
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests[0].url.params["created_at_max"], requests[2].url.params["created_at_min"])
        with SessionLocal(tenant_id=tid) as db:
            self.assertEqual(db.query(OwnSale).one().revenue, 15)
        with SessionLocal(tenant_id=self.b.get("/auth/me").json()["tenant_id"]) as db:
            self.assertEqual(db.query(OwnSale).count(), 0)
        synced = self.a.get("/store/status").json()
        self.assertEqual(synced["status"], "synced")
        with patch("sales_sync.httpx.Client", side_effect=httpx.ConnectError("offline")):
            self.assertEqual(sales_sync.sync_all()["failed"], 1)
        self.assertEqual(self.a.get("/store/status").json(), dict(synced, status="failed"))
        with patch("shopify_oauth.httpx.delete") as revoke:
            revoke.return_value.status_code = 200
            self.assertEqual(self.a.delete("/store/disconnect").json(), {"connected": False})
            self.assertEqual(revoke.call_args.kwargs["headers"]["X-Shopify-Access-Token"], "private-token")
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalar(text("SELECT count(*) FROM own_sales")), 0)
        self.assertEqual(self.a.get("/calibration/results").status_code, 404)
