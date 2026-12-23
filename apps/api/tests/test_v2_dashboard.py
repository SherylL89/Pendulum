"""/dashboard, /products and collections over v2 data. Run as described in test_signals.py."""

import os

import pytest
from sqlalchemy import text

from db import SessionLocal, engine
from models import ProductV2
from test_scraper import Store, clean, product, run, schema  # noqa: F401  (fixtures)
from test_signals import clients, day, no_watchlists, observe, watch  # noqa: F401

SOLD_OUT_AND_BACK = {"S": ["1", "0", "1"], "M": ["1", "0", "1"]}


def get(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def shop(clients):
    client, _ = clients
    dress, source = observe({"S": ["1@100", "1@100", "1@80/100"], "M": ["1@100", "0@100", "0@120"]})
    bag, _ = observe({"One": ["-", "-", "1@50"]}, title="Tote", category="Bags")
    watch(client, source)
    return client, dress, bag, source


def test_empty_without_a_watchlist(clients):
    client, _ = clients
    observe({"S": "11"})
    d = get(client, "/dashboard")
    assert d["stats"] == {"all_items": 0, "new_items": None, "sale_items": 0}
    assert (d["movers"], d["categories"], d["tracking"]["sources"]) == ([], [], 0)
    assert get(client, "/products")["total"] == 0
    assert get(client, "/dashboard/analytics")["total"] == 0


def test_dashboard(shop):
    client, dress, _, _ = shop
    d = get(client, "/dashboard")
    assert d["stats"] == {"all_items": 2, "new_items": 1, "sale_items": 1}
    assert (d["tracking"]["observed_on"], d["tracking"]["since"]) == (str(day(3)), str(day(1)))
    assert [(c["category"], c["count"], c["change"], c["new"]) for c in d["categories"]] == [
        ("Bags", 1, 1, 1), ("Dresses", 1, 0, 0)]
    # 100 + 100 became 80 + 120: no change overall, so not a mover
    assert d["movers"] == []


def test_movers_compare_only_variants_seen_both_days(clients):
    client, _ = clients
    pid, source = observe({"S": ["1@100", "1@90"], "XL": ["-", "1@500"]})
    watch(client, source)
    mover, = get(client, "/dashboard")["movers"]
    assert (mover["id"], mover["change_pct"], mover["change_since"]) == (pid, -10, str(day(1)))


def test_one_collection_has_no_comparison(clients):
    client, _ = clients
    _, source = observe({"S": "1"})
    watch(client, source)
    d = get(client, "/dashboard")
    assert d["stats"] == {"all_items": 1, "new_items": None, "sale_items": 0}
    assert d["categories"][0]["change"] is None
    assert get(client, "/products")["items"][0]["change_pct"] is None


def test_partial_runs_are_not_shown(clients):
    client, _ = clients
    pid, source = observe({"S": ["1@100", "1@10"]}, partial=(2,))
    watch(client, source)
    p = get(client, f"/products/{pid}")
    assert (p["price"], p["observed_on"], len(p["history"])) == (100, str(day(1)), 1)


def test_products_filters_and_order(shop):
    client, dress, bag, _ = shop
    ids = lambda q: [p["id"] for p in get(client, f"/products?{q}")["items"]]
    assert ids("category=Bags") == [bag]
    assert ids("price_min=60") == [dress] and ids("price_max=60") == [bag]
    assert ids("brand=Nobody") == [] and ids("color=%25") == []
    assert ids("sort=markdown") == [dress, bag]
    assert len(ids("sort=newest")) == 2
    assert ids("sort=markdown&limit=1&offset=1") == [bag]
    listing = get(client, "/products?category=Bags")
    assert (listing["total"], listing["categories"], listing["brands"]) == (1, ["Bags", "Dresses"], ["Real Brand"])
    assert client.get("/products?sort=sales").status_code == 422


def test_strongest_demand_first(clients):
    client, _ = clients
    _, source = observe({"S": "111"}, title="Plain")
    pid, _ = observe(SOLD_OUT_AND_BACK, title="Hit")
    watch(client, source)
    first = get(client, "/products")["items"][0]
    assert (first["id"], first["signal"]["signal_type"], first["signal"]["confidence"]) == (pid, "demand", "high")
    assert [p["id"] for p in get(client, "/dashboard/analytics")["in_demand"]] == [pid]


def test_product_detail(shop):
    client, dress, _, _ = shop
    p = get(client, f"/products/{dress}")
    assert (p["price"], p["price_max"], p["available"], p["variants"], p["currency"]) == (80, 120, 1, 2, "USD")
    assert [(v["size"], v["price"], v["compare_at_price"], v["available"], v["listed"]) for v in p["variant_list"]] == [
        ("S", 80, 100, True, True), ("M", 120, None, False, True)]
    assert [(h["date"], h["price_min"], h["price_max"], h["available"], h["discount_pct"]) for h in p["history"]] == [
        (str(day(1)), 100, 100, 2, 0), (str(day(2)), 100, 100, 1, 0), (str(day(3)), 80, 120, 1, 20)]
    assert len(get(client, f"/products/{dress}?date_from={day(3)}")["history"]) == 1
    assert client.get("/products/999999").status_code == 404


def test_delisted_product_keeps_its_last_observation(clients):
    client, _ = clients
    observe({"S": "111"}, title="Stays")
    pid, source = observe({"S": ["1@70", "-", "-"]}, title="Gone")
    watch(client, source)
    assert pid not in [p["id"] for p in get(client, "/products")["items"]]
    p = get(client, f"/products/{pid}")
    assert (p["price"], p["listed"], p["observed_on"], p["variant_list"][0]["listed"]) == (70, False, str(day(1)), False)


def test_analytics(shop):
    client, *_ = shop
    a = get(client, "/dashboard/analytics")
    assert (a["total"], a["in_demand"][:1] and a["in_demand"][0]["name"]) == (2, "Slip Dress")
    assert {s["name"]: s["count"] for s in a["sizes"]} == {"S": 1, "M": 1, "One": 1}
    assert [(b["brand"], b["currency"], b["min"], b["max"]) for b in a["price_range"]] == [("Real Brand", "USD", 50, 80)]
    assert sum(t["count"] for t in a["promotion"]) == 2
    assert a["assortment"][0]["change"] is None  # no 90 days of history
    assert get(client, "/dashboard/analytics?category=Bags")["total"] == 1


def test_collections_compare_and_similar(shop, clients):
    client, dress, bag, _ = shop
    cid = client.post("/collections", json={"name": "Mine"}).json()["id"]
    for pid in (bag, dress):
        assert client.post(f"/collections/{cid}/collect", json={"product_id": pid}).status_code == 200
    assert client.post(f"/collections/{cid}/collect", json={"product_id": 999999}).status_code == 404
    mine = next(c for c in get(client, "/collections") if c["id"] == cid)
    assert [p["id"] for p in mine["products"]] == [bag, dress]
    assert get(clients[1], "/collections") == []
    assert [p["id"] for p in get(client, f"/products/compare?ids={bag},x,{dress},999999")] == [bag, dress]
    assert get(client, f"/products/{dress}/similar") == []
    import embeddings
    if embeddings._vector_engine()[1] and not os.environ.get("TEST_VECTOR"):
        return  # the throwaway PostgreSQL may lack pgvector
    embeddings.ensure_schema()
    for pid, words in ((dress, "slip dress"), (bag, "tote")):
        embeddings.upsert(pid, embeddings.embed_text(words))
    assert [p["id"] for p in get(client, f"/products/{dress}/similar")] == [bag]
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM product_v2_embeddings"))


def test_trend_report_reads_v2(shop):
    import trend_agent
    client, *_ = shop
    with SessionLocal(tenant_id=client.tenant_id) as db:
        stats = trend_agent.gather(db)
    assert stats["products_on_sale"] == 1
    assert {c["category"] for c in stats["categories"]} == {"Bags", "Dresses"}


def test_collected_feed_reaches_the_dashboard(clients, run):
    client, _ = clients
    run(Store([product(1), product(2)]))
    with SessionLocal() as db:
        source = db.query(ProductV2.source_id).first()[0]
    watch(client, source)
    p = get(client, "/products")["items"][0]
    assert (p["name"], p["price"], p["price_max"], p["discount_pct"], p["currency"]) == ("Dress 1", 80, 100, 20, "GBP")
