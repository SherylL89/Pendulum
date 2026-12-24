"""Markdown Intelligence tests.

Covers: tenant scope, advertised discount arithmetic, actual price drop detection,
partial-run exclusion, single-run baseline (no comparison), and day-one sale
penetration.

Run from apps/api:
    /tmp/pendulum429env/bin/python -m pytest tests/test_markdown_intelligence.py -v
"""

import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET", "s" * 32)

from test_scraper import Store, clean, product, run, schema  # noqa: F401
from test_signals import day, no_watchlists, observe, watch  # noqa: F401

@pytest.fixture
def clients(schema):
    import main

    out = []
    for name in ("md-a", "md-b"):
        client = TestClient(main.app)
        body = {"email": f"{name}@example.com", "password": "very long password"}
        client.post("/auth/register", json=body)
        r = client.post("/auth/login", json=body)
        client.headers["Authorization"] = r.headers["Authorization"]
        client.tenant_id = client.get("/auth/me").json()["tenant_id"]
        out.append(client)
    return out


def get(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text
    return r.json()


# ───────────────────────── empty / no-watchlist ─────────────────────────


def test_empty_without_watchlist(clients):
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]})
    d = get(client, "/markdowns")
    assert d["total"] == 0
    assert d["advertised"]["count"] == 0
    assert d["price_drops"]["count"] == 0
    assert d["tracking"]["sources"] == 0
    assert get(client, "/markdowns/products")["total"] == 0


def test_empty_no_complete_runs(clients):
    """Before any complete run, the summary is zeroed out."""
    client, _ = clients
    # partial=True means run is not complete
    pid, source = observe({"S": ["1@80/100"]}, partial=(1,))
    watch(client, source)
    d = get(client, "/markdowns")
    assert d["total"] == 0
    assert d["tracking"]["sources"] == 1
    assert "No comparison" in d["price_drops"]["note"]


# ───────────────────────── tenant scope ─────────────────────────


def test_tenant_scope(clients):
    """Each tenant sees only their own watched sources."""
    a, b = clients
    pa, sa = observe({"S": ["1@80/100", "1@80/100"]}, title="A-only")
    pb, sb = observe({"S": ["1@60/100", "1@60/100"]}, title="B-only", url="https://b.test")
    watch(a, sa)
    watch(b, sb)

    da = get(a, "/markdowns")
    db_ = get(b, "/markdowns")

    assert da["total"] == 1
    assert da["by_store"][0]["url"] == "https://shop.test"
    assert db_["total"] == 1
    assert db_["by_store"][0]["url"] == "https://b.test"

    # Products endpoint also scoped
    a_items = get(a, "/markdowns/products")["items"]
    assert len(a_items) == 1 and a_items[0]["id"] == pa

    b_items = get(b, "/markdowns/products")["items"]
    assert len(b_items) == 1 and b_items[0]["id"] == pb


# ───────────────────────── advertised discount arithmetic ─────────────────────────


def test_advertised_discount_penetration(clients):
    """Two products: one with compare_at, one without. Penetration = 50 %."""
    client, _ = clients
    # 20 % off (80/100)
    p_disc, source = observe({"S": ["1@80/100"]}, title="Marked Down")
    # Full price
    p_full, _ = observe({"M": ["1@100"]}, title="Full Price", url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns")
    assert d["total"] == 2
    assert d["advertised"]["count"] == 1
    assert d["advertised"]["penetration_pct"] == 50.0
    assert d["advertised"]["avg_discount_pct"] == 20.0


def test_advertised_discount_tiers(clients):
    """Products land in the right tiers."""
    client, _ = clients
    observe({"S": ["1@90/100"]}, title="10off")   # 10 % → Up to 20%
    observe({"S": ["1@70/100"]}, title="30off", url="https://shop.test")   # 30 % → 20-40%
    observe({"S": ["1@50/100"]}, title="50off", url="https://shop.test")   # 50 % → 40-60%
    observe({"S": ["1@30/100"]}, title="70off", url="https://shop.test")   # 70 % → 60%+
    _, source = observe({"S": ["1@100"]}, title="Full", url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns")
    tiers = {t["tier"]: t["count"] for t in d["advertised"]["by_tier"]}
    assert tiers["Up to 20%"] == 1
    assert tiers["20–40%"] == 1
    assert tiers["40–60%"] == 1
    assert tiers["Over 60%"] == 1


def test_advertised_discount_avg_excludes_full_price(clients):
    """avg_discount_pct is computed only over products with discount_pct > 0."""
    client, _ = clients
    # 20% and 40% discounted → average = 30%
    observe({"S": ["1@80/100"]}, title="Disc1")
    _, source = observe({"S": ["1@60/100"]}, title="Disc2", url="https://shop.test")
    observe({"S": ["1@100"]}, title="Full", url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns")
    assert d["advertised"]["count"] == 2
    assert d["advertised"]["avg_discount_pct"] == 30.0


# ───────────────────────── actual price drops ─────────────────────────


def test_actual_price_drop_detected(clients):
    """A variant that dropped price between baseline and latest run is counted."""
    client, _ = clients
    # Day 1 at 100, day 2 at 80
    p, source = observe({"S": ["1@100", "1@80"]})
    watch(client, source)

    d = get(client, "/markdowns")
    assert d["price_drops"]["count"] == 1
    assert d["price_drops"]["comparable"] == 1
    # Drop is 20 %; avg_drop_pct = 20
    assert d["price_drops"]["avg_drop_pct"] == 20.0

    # Visible in the product list as a negative change_pct
    items = get(client, "/markdowns/products?only_drops=true")["items"]
    assert len(items) == 1 and items[0]["id"] == p
    assert items[0]["change_pct"] == pytest.approx(-20.0, abs=0.1)


def test_price_increase_not_a_drop(clients):
    client, _ = clients
    observe({"S": ["1@80", "1@100"]})
    _, source = observe({"S": ["1@100", "1@100"]}, title="Flat", url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns")
    assert d["price_drops"]["count"] == 0
    assert d["price_drops"]["comparable"] == 2


def test_no_drop_data_without_baseline(clients):
    """Single complete run → no comparable variants → no drop data."""
    client, _ = clients
    _, source = observe({"S": ["1@80/100"]})
    watch(client, source)

    d = get(client, "/markdowns")
    assert d["price_drops"]["comparable"] == 0
    assert d["price_drops"]["count"] == 0
    assert "No comparison" in d["price_drops"]["note"]


# ───────────────────────── partial runs excluded ─────────────────────────


def test_partial_run_excluded_from_comparison(clients):
    """A partial run must not be used as baseline or latest."""
    client, _ = clients
    # Day 1 complete at 100, day 2 partial at 60, day 3 complete at 100
    # Only days 1 and 3 (complete) count; price unchanged.
    p, source = observe({"S": ["1@100", "1@60", "1@100"]}, partial=(2,))
    watch(client, source)

    d = get(client, "/markdowns")
    # price at day1=100, day3=100 → no drop
    assert d["price_drops"]["count"] == 0
    assert d["price_drops"]["comparable"] == 1


# ───────────────────────── category and store breakdown ─────────────────────────


def test_by_category_breakdown(clients):
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Dress", category="Dresses")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Bag", category="Bags",
                        url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns")
    by_cat = {r["category"]: r for r in d["by_category"]}
    assert by_cat["Dresses"]["discounted"] == 1
    assert by_cat["Dresses"]["discounted_pct"] == 100.0
    assert by_cat["Bags"]["discounted"] == 0


def test_by_store_breakdown(clients):
    client, _ = clients
    _, sa = observe({"S": ["1@80/100", "1@80/100"]}, title="A")
    _, sb = observe({"S": ["1@100", "1@100"]}, title="B", url="https://b.test")
    watch(client, sa, sb)

    d = get(client, "/markdowns")
    by_url = {r["url"]: r for r in d["by_store"]}
    assert by_url["https://shop.test"]["discounted"] == 1
    assert by_url["https://b.test"]["discounted"] == 0
    assert by_url["https://shop.test"]["complete_runs"] >= 2


def test_by_currency_breakdown(clients):
    client, _ = clients
    # shop.test has GBP currency (set in test_scraper.Store default meta)
    _, source = observe({"S": ["1@80/100"]})
    watch(client, source)

    d = get(client, "/markdowns")
    # Currency is set to GBP by the scraper fixture (meta.currency = "GBP")
    # but observe() uses Source directly with currency="USD" (from test_signals observe())
    assert len(d["by_currency"]) >= 1
    cur = d["by_currency"][0]
    assert "total" in cur and "discounted" in cur and "discounted_pct" in cur


# ───────────────────────── day-one sale penetration ─────────────────────────


def test_day_one_sale_penetration(clients):
    """Products with a compare_at discount on their very first collected day."""
    client, _ = clients
    # This product's first snapshot is day 1 and has compare_at > price
    p_disc, source = observe({"S": ["1@80/100", "1@80/100"]}, title="Intro Sale")
    # This product's first snapshot is day 1 at full price
    p_full, _ = observe({"S": ["1@100", "1@100"]}, title="Full", url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns?days=30")
    ds = d["day_one_sale"]
    # Both products were first seen within the lookback window
    assert ds["new_products"] == 2
    assert ds["with_discount"] == 1
    assert ds["penetration_pct"] == 50.0


def test_day_one_sale_zero_without_runs(clients):
    client, _ = clients
    observe({"S": ["1@80/100"]}, partial=(1,))
    d = get(client, "/markdowns")
    assert d["day_one_sale"]["new_products"] == 0


# ───────────────────────── filter and sort ─────────────────────────


def test_category_filter(clients):
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Dress", category="Dresses")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Bag", category="Bags",
                        url="https://shop.test")
    watch(client, source)

    d = get(client, "/markdowns?category=Dresses")
    assert d["total"] == 1
    assert d["advertised"]["count"] == 1

    prods = get(client, "/markdowns/products?category=Bags")
    assert prods["total"] == 1
    assert prods["items"][0]["category"] == "Bags"


def test_source_filter(clients):
    client, _ = clients
    _, sa = observe({"S": ["1@80/100", "1@80/100"]}, title="A")
    p_b, sb = observe({"S": ["1@100", "1@100"]}, title="B", url="https://b.test")
    watch(client, sa, sb)

    d = get(client, f"/markdowns?source_id={sb}")
    assert d["total"] == 1
    assert d["advertised"]["count"] == 0

    prods = get(client, f"/markdowns/products?source_id={sb}")
    assert prods["total"] == 1 and prods["items"][0]["id"] == p_b


def test_only_advertised_filter(clients):
    client, _ = clients
    p_disc, source = observe({"S": ["1@80/100"]}, title="Sale")
    observe({"S": ["1@100"]}, title="Full", url="https://shop.test")
    watch(client, source)

    prods = get(client, "/markdowns/products?only_advertised=true")
    assert prods["total"] == 1 and prods["items"][0]["id"] == p_disc


def test_only_drops_filter(clients):
    client, _ = clients
    p_drop, source = observe({"S": ["1@100", "1@80"]}, title="Dropped")
    observe({"S": ["1@100", "1@100"]}, title="Stable", url="https://shop.test")
    watch(client, source)

    prods = get(client, "/markdowns/products?only_drops=true")
    assert prods["total"] == 1 and prods["items"][0]["id"] == p_drop


def test_sort_by_discount(clients):
    client, _ = clients
    p_30, source = observe({"S": ["1@70/100"]}, title="30off")
    p_20, _ = observe({"S": ["1@80/100"]}, title="20off", url="https://shop.test")
    p_full, _ = observe({"S": ["1@100"]}, title="Full", url="https://shop.test")
    watch(client, source)

    prods = get(client, "/markdowns/products?sort=discount")
    ids = [i["id"] for i in prods["items"]]
    # 30% first, then 20%, then full price
    assert ids.index(p_30) < ids.index(p_20)
    assert ids.index(p_20) < ids.index(p_full)


def test_sort_by_drop(clients):
    client, _ = clients
    p_big, source = observe({"S": ["1@100", "1@60"]}, title="BigDrop")  # 40% drop
    p_small, _ = observe({"S": ["1@100", "1@90"]}, title="SmallDrop", url="https://shop.test")  # 10% drop
    watch(client, source)

    prods = get(client, "/markdowns/products?sort=drop")
    ids = [i["id"] for i in prods["items"]]
    assert ids.index(p_big) < ids.index(p_small)


def test_pagination(clients):
    client, _ = clients
    for i in range(3):
        observe({"S": [f"1@{80 + i * 5}"]}, title=f"P{i}", url="https://shop.test")
    _, source = observe({"S": ["1@100"]}, title="P3", url="https://shop.test")
    watch(client, source)

    all_prods = get(client, "/markdowns/products")
    assert all_prods["total"] == 4
    page1 = get(client, "/markdowns/products?limit=2&offset=0")
    page2 = get(client, "/markdowns/products?limit=2&offset=2")
    assert len(page1["items"]) == 2 and len(page2["items"]) == 2
    ids_1 = {i["id"] for i in page1["items"]}
    ids_2 = {i["id"] for i in page2["items"]}
    assert ids_1.isdisjoint(ids_2)


# ───────────────────────── filter response includes filter options ─────────────────────────


def test_summary_includes_filter_options(clients):
    client, _ = clients
    _, source = observe({"S": ["1@80/100"]})
    watch(client, source)

    d = get(client, "/markdowns")
    assert "categories" in d["filters"]
    assert "sources" in d["filters"]
    # At least one source entry with id, url, currency
    s = d["filters"]["sources"][0]
    assert "id" in s and "url" in s and "currency" in s


def test_drop_uses_average_across_matched_sizes(clients):
    client, _ = clients
    _, source = observe({"S": ["1@100", "1@80"], "M": ["1@100", "1@110"]})
    watch(client, source)
    assert get(client, "/markdowns")["price_drops"]["avg_drop_pct"] == 5
    items = get(client, "/markdowns/products?only_drops=true")["items"]
    assert items[0]["change_pct"] == -5
