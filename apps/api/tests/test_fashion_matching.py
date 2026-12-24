"""Run with the same disposable DB setup as test_scraper.py."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_scraper import clean, schema  # noqa: F401
from test_signals import day, no_watchlists, observe, watch  # noqa: F401

import fashion_matching as matching
from db import SessionLocal
from fashion_rules import classify, compare
from models import Source, Tenant


def profile(title, **fields):
    return classify(SimpleNamespace(title=title, **fields))


def test_crosswalk_and_field_evidence():
    p = profile("Floral V-neck midi shirt dress", normalized_material="Linen")
    assert p["shopify"] == "aa-1-4" and p["category_id"] == 10
    assert p["attributes"]["Neck"]["attribute_id"] == 183
    assert p["attributes"]["Material"]["field"] == "normalized_material"
    assert profile("Cotton dress shirt")["kind"] == "Shirt"
    assert profile("Essential", raw_category="T-Shirts")["kind"] == "T-shirt"
    assert profile("Classic") is None
    assert profile("Black dress shoes") is None
    assert "Material" not in profile("Silk linen dress")["attributes"]
    assert compare(p, profile("Floral v neck midi dress"))["strength"] == "Strong"


@pytest.mark.parametrize("other", ["Blue jeans", "Blue high-rise skinny jeans", "High waist wide leg trousers",
                                   "Low waist wide leg jeans", "Blue wide leg jeans for men"])
def test_no_color_only_or_conflicting_matches(other):
    assert compare(profile("Women's blue high waist wide leg jeans"), profile(other)) is None


def test_misleading_keywords_and_normalized_fields():
    assert profile("Floral bikini top") is None
    assert profile("Silk top", normalized_category="Swimwear") is None
    assert compare(profile("Faux leather jacket", normalized_material="Leather"), profile("Leather jacket")) is None
    p = profile("Luna", normalized_category="Dresses", normalized_print="Checks", normalized_material="Tweed")
    assert compare(p, profile("Plaid tweed dress"))["strength"] == "Strong"


def test_entire_pinned_crosswalk_is_resolvable():
    from fashion_rules import GARMENTS, RULES, STYLES, VOCAB

    for kind, (shop, category, aliases) in GARMENTS.items():
        for alias in aliases.split("|"):
            p = profile(alias)
            assert p["kind"] == kind
            assert p["shopify"] == "aa-1-" + shop and p["category_id"] == category
    for group in (*RULES.values(), *STYLES.values()):
        for aid in group.values():
            if aid is not None:
                assert VOCAB["attributes"][str(aid)]


@pytest.fixture
def client():
    with SessionLocal() as db:
        tenant = Tenant()
        db.add(tenant)
        db.commit()
        tid = tenant.id
    app = FastAPI()
    app.include_router(matching.router)
    app.dependency_overrides[matching.current_tenant] = lambda: tid

    def scoped():
        with SessionLocal(tenant_id=tid) as db:
            yield db

    app.dependency_overrides[matching.get_db] = scoped
    c = TestClient(app)
    c.tenant_id = tid
    return c


def test_latest_complete_isolation_and_prices(client, monkeypatch):
    anchor, a = observe({"M": "1"}, title="Linen midi dress")
    observe({"M": "1"}, title="Another linen midi dress")
    first, b = observe({"S": ["1@120", "1@90", "1@10"], "M": ["1@80", "1@70", "-"]},
                       url="https://b.test", title="Black linen midi dress", partial=(3,))
    second, _ = observe({"S": "11"}, url="https://b.test", title="Red linen midi dress")
    gone, _ = observe({"S": "1-"}, url="https://b.test", title="Old linen midi dress")
    hidden, h = observe({"S": "1"}, url="https://hidden.test", title="Private linen midi dress")
    with SessionLocal() as db:
        other = Tenant()
        db.add(other)
        db.commit()
        watch(SimpleNamespace(tenant_id=other.id), h)
    watch(client, h, active=False)
    watch(client, a, b)
    assert client.get("/matches/search?q=private").json()["items"] == []
    assert client.get("/matches/search?q=%25").json()["items"] == []
    for pid in (gone, hidden):
        assert client.get(f"/matches/{pid}").json()["product"] is None
    monkeypatch.setattr(matching, "PAGE", 1)
    path = f"/matches/{anchor}"
    assert client.get(path).json()["matches"][0]["delta"] is None
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", '{"https://shop.test":"US","https://b.test":"US"}')
    data = client.get(path).json()
    match, = data["matches"]
    assert match["id"] == first and data["next"] == 1
    assert match["observed_on"] == str(day(2))
    assert match["price"] == 70 and match["delta"] == -30
    assert client.get(f"{path}?after=1").json()["matches"][0]["id"] == second
    for currency in ("CAD", "XXX"):
        with SessionLocal() as db:
            db.get(Source, b).currency = currency
            db.commit()
        matches = client.get(path).json()["matches"]
        if currency == "XXX":
            assert matches == []
        else:
            assert matches[0]["delta"] is None


def test_partial_only_and_sparse(client):
    missing, a = observe({"S": "1"}, partial=(1,))
    sparse, b = observe({"S": "1"}, url="https://sparse.test", title="Black dress")
    watch(client, a, b)
    assert client.get(f"/matches/{missing}").json()["product"] is None
    assert [x["id"] for x in client.get("/matches/search").json()["items"]] == [sparse]
    data = client.get(f"/matches/{sparse}").json()
    assert not data["matches"] and "little detail" in data["reason"]


def test_offer_required_on_both_sides(client, monkeypatch):
    anchor, a = observe({"S": ["0@12"], "M": ["1@80"]}, title="Linen midi dress")
    url = "https://b.test"
    mixed, b = observe({"S": ["0@12"], "M": ["1@60/80"]}, url=url, title="Black linen midi dress")
    gone, _ = observe({"S": ["0@12"]}, url=url, title="Blue linen midi dress")
    invalid, _ = observe({"S": ["1@0/80"]}, url=url, title="Green linen midi dress")
    watch(client, a, b)
    for pid in (gone, invalid):
        assert client.get(f"/matches/{pid}").json()["product"] is None
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", '{"https://shop.test":"US","https://b.test":"CA"}')
    assert client.get(f"/matches/{anchor}").json()["matches"][0]["delta"] is None
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", '{"https://shop.test":"US","https://b.test":"US"}')
    match, = client.get(f"/matches/{anchor}").json()["matches"]
    assert (match["id"], match["price"], match["delta"]) == (mixed, 60, -25)
    assert match["discount_offer"]["size"] == "M"


def test_global_ranking_pagination_and_same_day_refresh(client):
    from benchmark_matches import seed
    from models import ProductV2, VariantSnapshot

    with SessionLocal() as db:
        tenant = seed(db, size=3001, stores=4)
    # The route is invoked directly to exercise a second tenant on the same catalog.
    assert client.get("/matches/1").json()["product"] is None
    with SessionLocal(tenant_id=tenant) as db:
        def page(start=0):
            return matching.matches(1, start, tenant, db)

        first = page()
        assert first["checked"] > 600 and first["matches"][0]["id"] == 3001
        assert first["matches"][0]["relationship"] == "Comparable style"
        ids = lambda result: [item["id"] for item in result["matches"]]
        assert ids(page()) == ids(first)
        second = page(first["next"])
        assert len(set(ids(first) + ids(second))) == 24
        assert ids(first)[1:] + ids(second) == sorted(ids(first)[1:] + ids(second))
        db.get(ProductV2, 3001).title = "Cotton mini dress"
        db.get(ProductV2, 3000).title = "Black linen midi wrap dress"
        db.commit()
        assert ids(page())[0] == 3000
        db.query(VariantSnapshot).filter_by(variant_id=3000).update({"available": False})
        db.commit()
        assert 3000 not in ids(page())


def test_bronwyn_blanca_caveats_and_expiry(client, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from models import SourceRun

    anchor, a = observe({"S": ["1@226"]}, title="Bronwyn black linen midi dress")
    candidate, b = observe({"M": ["1@210/350"], "S": ["0@12"]},
                           title="Blanca black satin midi dress", url="https://b.test")
    watch(client, a, b)
    monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", '{"https://shop.test":"US","https://b.test":"US"}')
    path = f"/matches/{anchor}"
    item, = client.get(path).json()["matches"]
    assert item["id"] == candidate and item["relationship"] == "Weak alternative"
    assert item["differences"] == ["Material"] and item["discount_pct"] == 40
    assert item["delta"] == -7.1 and item["eligible_variants"] == 1
    with SessionLocal() as db:
        db.query(SourceRun).filter_by(source_id=b).update({
            "completed_at": datetime.now(timezone.utc) - timedelta(hours=27)})
        db.commit()
    result = client.get(path).json()
    assert result["matches"] == [] and "No suitable match" in result["reason"]
    assert client.get(f"/matches/{candidate}").json()["product"] is None
