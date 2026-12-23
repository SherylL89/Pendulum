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
