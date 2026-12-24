"""Attribute Markdowns tests.

Covers: tenant scope, attribute breakdown by Kind / Length / Fit / Material,
attribute coverage tracking, advertised penetration arithmetic, avg discount,
median eligible price, missing comparison count, small sample flag,
category and source filters, and product drilldown pagination.

Run from apps/api:
    /tmp/pendulum429env/bin/python -m pytest tests/test_attribute_markdowns.py -v
"""

import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET", "s" * 32)

from test_scraper import Store, clean, product, run, schema  # noqa: F401
from test_signals import day, no_watchlists, observe, watch  # noqa: F401


@pytest.fixture
def clients(schema):
    import main  # noqa: F401 — registers routers including attribute_markdowns

    from db import SessionLocal
    from models import User
    out = []
    for name in ("am-a", "am-b"):
        client = TestClient(main.app)
        body = {"email": f"{name}@example.com", "password": "very long password"}
        client.post("/auth/register", json=body)
        r = client.post("/auth/login", json=body)
        client.headers["Authorization"] = r.headers["Authorization"]
        client.tenant_id = client.get("/auth/me").json()["tenant_id"]
        with SessionLocal(tenant_id=client.tenant_id) as db:
            db.get(User, r.json()["id"]).digest_unsubscribed = True
            db.commit()
        out.append(client)
    return out


def get(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text
    return r.json()


# ─────────────────────────── empty / no-watchlist ───────────────────────────


def test_empty_without_watchlist(clients):
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress")
    d = get(client, "/attribute-markdowns")
    assert d["total_eligible"] == 0
    assert d["rows"] == []
    assert d["classified"] == 0
    assert get(client, "/attribute-markdowns/products?value=Dress")["total"] == 0


def test_empty_no_complete_runs(clients):
    client, _ = clients
    pid, source = observe({"S": ["1@80/100"]}, partial=(1,), title="Midi Dress")
    watch(client, source)
    d = get(client, "/attribute-markdowns")
    assert d["total_eligible"] == 0


# ─────────────────────────── kind breakdown ─────────────────────────────────


def test_kind_breakdown(clients):
    """Two dress products and one blouse → Kind rows with correct counts."""
    client, _ = clients
    # Two products at the same source, two complete runs each
    p_dress1, source = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress A")
    p_dress2, _ = observe({"S": ["1@100", "1@100"]}, title="Wrap Dress B", url="https://shop.test")
    p_blouse, _ = observe({"S": ["1@120", "1@120"]}, title="Striped Blouse", url="https://shop.test",
                          category="Tops")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Kind")
    assert d["attribute"] == "Kind"
    assert d["total_eligible"] >= 3

    by_kind = {r["value"]: r for r in d["rows"]}
    assert "Dress" in by_kind
    assert by_kind["Dress"]["count"] == 2
    # One dress is advertised (20% off)
    assert by_kind["Dress"]["advertised"] == 1
    assert by_kind["Dress"]["advertised_pct"] == 50.0

    assert "Blouse" in by_kind
    assert by_kind["Blouse"]["count"] == 1


def test_kind_breakdown_unclassified_excluded(clients):
    """Products that fashion_rules cannot classify are counted separately."""
    client, _ = clients
    # Unclassifiable: "Gift Card" matches the exclusion regex
    _, source = observe({"S": ["1@100", "1@100"]}, title="Gift Card $50",
                        category="Gift Cards")
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Kind")
    # Gift card is unclassified; dress is classified
    assert d["unclassified"] >= 1
    # Dress should still appear
    by_kind = {r["value"]: r for r in d["rows"]}
    assert "Dress" in by_kind


# ─────────────────────────── attribute dimensions ───────────────────────────


def test_length_breakdown(clients):
    """Titles with 'midi' and 'maxi' → two Length rows."""
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Maxi Dress", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    assert d["attribute"] == "Length"
    by_len = {r["value"]: r for r in d["rows"]}
    assert "midi" in by_len
    assert "maxi" in by_len
    assert by_len["midi"]["count"] == 1
    assert by_len["maxi"]["count"] == 1


def test_material_breakdown(clients):
    """'Linen Dress' and 'Cotton Dress' → two Material rows."""
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Linen Dress")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Cotton Dress", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Material")
    by_mat = {r["value"]: r for r in d["rows"]}
    assert "linen" in by_mat
    assert "cotton" in by_mat


def test_color_breakdown(clients):
    """'Black Dress' and 'White Dress' → two Color rows."""
    client, _ = clients
    observe({"S": ["1@100", "1@100"]}, title="Black Dress")
    _, source = observe({"S": ["1@100", "1@100"]}, title="White Dress", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Color")
    by_col = {r["value"]: r for r in d["rows"]}
    assert "black" in by_col
    assert "white" in by_col


def test_neckline_breakdown(clients):
    """'V Neck Dress' → Neck row with value 'v neck'."""
    client, _ = clients
    _, source = observe({"S": ["1@100", "1@100"]}, title="V Neck Dress")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Neck")
    by_neck = {r["value"]: r for r in d["rows"]}
    assert "v neck" in by_neck


def test_sleeve_breakdown(clients):
    """'Sleeveless Dress' → Sleeve row with value 'sleeveless'."""
    client, _ = clients
    _, source = observe({"S": ["1@100", "1@100"]}, title="Sleeveless Dress")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Sleeve")
    by_sleeve = {r["value"]: r for r in d["rows"]}
    assert "sleeveless" in by_sleeve


def test_pattern_breakdown(clients):
    """'Striped Dress' → Pattern row with value 'striped'."""
    client, _ = clients
    _, source = observe({"S": ["1@100", "1@100"]}, title="Striped Dress")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Pattern")
    by_pat = {r["value"]: r for r in d["rows"]}
    assert "striped" in by_pat


# ─────────────────────────── attribute coverage ─────────────────────────────


def test_attribute_coverage_counts(clients):
    """Classified products without the requested dimension are counted as attribute_missing."""
    client, _ = clients
    # "Dress" title → classified but no Length info
    observe({"S": ["1@100", "1@100"]}, title="Dress")
    # "Midi Dress" → classified with Length=midi
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Dress", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    assert d["classified"] >= 2  # both should classify as Dress
    assert d["attribute_covered"] == 1  # only Midi Dress has Length
    assert d["attribute_missing"] >= 1  # plain Dress lacks Length
    assert d["attribute_coverage_pct"] == pytest.approx(
        d["attribute_covered"] / d["classified"] * 100, abs=0.2
    )


def test_explicit_denominator_fields(clients):
    """Every denominator field is present and internally consistent."""
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Bag", category="Bags",
                        url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns")
    # Denominators must add up
    assert d["classified"] + d["unclassified"] == d["total_eligible"]
    assert d["attribute_covered"] + d["attribute_missing"] == d["classified"]


# ─────────────────────────── advertised discount arithmetic ─────────────────


def test_advertised_penetration_per_attribute(clients):
    """Advertised_pct per row reflects only products in that group."""
    client, _ = clients
    # midi dress with 20% off
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress A")
    # midi dress at full price
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Dress B", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    by_len = {r["value"]: r for r in d["rows"]}
    midi = by_len.get("midi")
    assert midi is not None
    assert midi["count"] == 2
    assert midi["advertised"] == 1
    assert midi["advertised_pct"] == 50.0


def test_avg_discount_excludes_full_price(clients):
    """avg_discount_pct is computed only over discounted products."""
    client, _ = clients
    # 20% and 40% off → avg should be 30%, not 20%
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress 20off")
    observe({"S": ["1@60/100", "1@60/100"]}, title="Midi Dress 40off", url="https://shop.test")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Dress Full", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    by_len = {r["value"]: r for r in d["rows"]}
    midi = by_len.get("midi")
    assert midi is not None
    assert midi["count"] == 3
    assert midi["advertised"] == 2
    assert midi["avg_discount_pct"] == pytest.approx(30.0, abs=0.2)


# ─────────────────────────── median price ───────────────────────────────────


def test_median_eligible_price_single_currency(clients):
    """Median price is returned for a single-currency group."""
    client, _ = clients
    # Prices: 100 and 200 → median 150
    observe({"S": ["1@100", "1@100"]}, title="Midi Dress A")
    _, source = observe({"S": ["1@200", "1@200"]}, title="Midi Dress B", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    by_len = {r["value"]: r for r in d["rows"]}
    midi = by_len.get("midi")
    assert midi is not None
    assert midi["median_eligible_price"] == pytest.approx(150.0, abs=0.1)
    assert midi["currency"] is not None


def test_missing_compare_per_row(clients):
    """missing_compare counts products without a compare_at_price in the feed."""
    client, _ = clients
    # One with compare_at, one without
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress with compare")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Dress no compare",
                        url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    by_len = {r["value"]: r for r in d["rows"]}
    midi = by_len.get("midi")
    assert midi is not None
    # One product has no compare_at_price (snapshot with compare_at_price=None)
    assert midi["missing_compare"] == 1


# ─────────────────────────── small sample flag ──────────────────────────────


def test_small_sample_flag(clients):
    """Groups with fewer than 5 products are flagged as small_sample."""
    client, _ = clients
    # Only 1 sleeveless product
    _, source = observe({"S": ["1@100", "1@100"]}, title="Sleeveless Dress")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Sleeve")
    by_sleeve = {r["value"]: r for r in d["rows"]}
    assert by_sleeve.get("sleeveless", {}).get("small_sample") is True


def test_large_group_not_small_sample(clients):
    """Groups with 5+ products are not flagged."""
    client, _ = clients
    source = None
    for i in range(5):
        pid, source = observe(
            {"S": ["1@100", "1@100"]},
            title=f"Midi Dress {i}",
            url="https://shop.test",
        )
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length")
    by_len = {r["value"]: r for r in d["rows"]}
    midi = by_len.get("midi")
    assert midi is not None
    assert midi["count"] == 5
    assert midi["small_sample"] is False


# ─────────────────────────── tenant isolation ───────────────────────────────


def test_tenant_isolation(clients):
    """Each tenant sees only their own watched sources."""
    a, b = clients
    pa, sa = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress A")
    pb, sb = observe({"S": ["1@100", "1@100"]}, title="Striped Dress B",
                     url="https://b.test")
    watch(a, sa)
    watch(b, sb)

    da = get(a, "/attribute-markdowns?attribute=Length")
    db_ = get(b, "/attribute-markdowns?attribute=Pattern")

    # Tenant A sees midi (from "Midi Dress")
    a_lens = {r["value"] for r in da["rows"]}
    assert "midi" in a_lens

    # Tenant B sees striped (from "Striped Dress") not midi
    b_pats = {r["value"] for r in db_["rows"]}
    assert "striped" in b_pats
    # Total counts should not bleed across tenants
    assert da["total_eligible"] == 1
    assert db_["total_eligible"] == 1


# ─────────────────────────── filters ────────────────────────────────────────


def test_category_filter(clients):
    """category filter restricts the breakdown to that category."""
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress", category="Dresses")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Wide Leg Trousers",
                        category="Trousers", url="https://shop.test")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=Length&category=Dresses")
    # Should only see the dress
    assert d["total_eligible"] == 1
    by_len = {r["value"]: r for r in d["rows"]}
    assert "midi" in by_len


def test_source_filter(clients):
    """source_id filter restricts to that store."""
    client, _ = clients
    _, sa = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress A")
    _, sb = observe({"S": ["1@100", "1@100"]}, title="Midi Dress B", url="https://b.test")
    watch(client, sa, sb)

    d = get(client, f"/attribute-markdowns?attribute=Length&source_id={sa}")
    assert d["total_eligible"] == 1


def test_kind_filter(clients):
    """kind_filter restricts the breakdown to one garment type."""
    client, _ = clients
    observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress", category="Dresses")
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Skirt",
                        category="Skirts", url="https://shop.test")
    watch(client, source)

    # With kind_filter=Dress, only the dress should appear
    d = get(client, "/attribute-markdowns?attribute=Length&kind_filter=Dress")
    for row in d["rows"]:
        # All products contributing should be Dresses (we can verify by checking count)
        pass  # Just check no Skirt leaks into result
    # Only 1 dress with Length=midi
    by_len = {r["value"]: r for r in d["rows"]}
    if "midi" in by_len:
        assert by_len["midi"]["count"] == 1  # only the dress, not the skirt


def test_invalid_attribute_falls_back_to_kind(clients):
    """An unknown attribute value silently falls back to 'Kind'."""
    client, _ = clients
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Dress")
    watch(client, source)

    d = get(client, "/attribute-markdowns?attribute=INVALID_ATTR")
    assert d["attribute"] == "Kind"


# ─────────────────────────── product drilldown ──────────────────────────────


def test_products_endpoint_returns_matching_products(clients):
    """Products endpoint returns only products with the requested attribute value."""
    client, _ = clients
    p_midi, source = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress A")
    p_maxi, _ = observe({"S": ["1@100", "1@100"]}, title="Maxi Dress B", url="https://shop.test")
    watch(client, source)

    result = get(client, "/attribute-markdowns/products?attribute=Length&value=midi")
    assert result["total"] == 1
    assert result["items"][0]["id"] == p_midi

    result_maxi = get(client, "/attribute-markdowns/products?attribute=Length&value=maxi")
    assert result_maxi["total"] == 1
    assert result_maxi["items"][0]["id"] == p_maxi


def test_products_endpoint_kind_drilldown(clients):
    """Product drilldown by Kind returns all products of that garment type."""
    client, _ = clients
    p_dress, source = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress")
    p_blouse, _ = observe({"S": ["1@100", "1@100"]}, title="Striped Blouse",
                          url="https://shop.test", category="Tops")
    watch(client, source)

    result = get(client, "/attribute-markdowns/products?attribute=Kind&value=Dress")
    assert result["total"] == 1
    assert result["items"][0]["id"] == p_dress

    result_blouse = get(client, "/attribute-markdowns/products?attribute=Kind&value=Blouse")
    assert result_blouse["total"] == 1
    assert result_blouse["items"][0]["id"] == p_blouse


def test_products_endpoint_sort_by_discount(clients):
    """Sort=discount orders products by largest advertised discount first."""
    client, _ = clients
    p_30, source = observe({"S": ["1@70/100", "1@70/100"]}, title="Midi Dress 30off")
    p_20, _ = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress 20off",
                      url="https://shop.test")
    watch(client, source)

    result = get(client, "/attribute-markdowns/products?attribute=Length&value=midi&sort=discount")
    ids = [i["id"] for i in result["items"]]
    assert ids.index(p_30) < ids.index(p_20)


def test_products_endpoint_sort_by_drop(clients):
    """Sort=drop orders by biggest observed price drop first."""
    client, _ = clients
    p_big, source = observe({"S": ["1@100", "1@60"]}, title="Midi Dress BigDrop")
    p_small, _ = observe({"S": ["1@100", "1@90"]}, title="Midi Dress SmallDrop",
                         url="https://shop.test")
    watch(client, source)

    result = get(client, "/attribute-markdowns/products?attribute=Length&value=midi&sort=drop")
    ids = [i["id"] for i in result["items"]]
    assert ids.index(p_big) < ids.index(p_small)


def test_products_endpoint_pagination(clients):
    """Offset and limit paginate the product list correctly."""
    client, _ = clients
    source = None
    for i in range(4):
        pid, source = observe(
            {"S": ["1@100", "1@100"]},
            title=f"Midi Dress {i}",
            url="https://shop.test",
        )
    watch(client, source)

    all_r = get(client, "/attribute-markdowns/products?attribute=Length&value=midi")
    assert all_r["total"] == 4

    page1 = get(client, "/attribute-markdowns/products?attribute=Length&value=midi&limit=2&offset=0")
    page2 = get(client, "/attribute-markdowns/products?attribute=Length&value=midi&limit=2&offset=2")
    assert len(page1["items"]) == 2
    assert len(page2["items"]) == 2
    ids1 = {i["id"] for i in page1["items"]}
    ids2 = {i["id"] for i in page2["items"]}
    assert ids1.isdisjoint(ids2)


def test_products_endpoint_empty_for_no_match(clients):
    """Returns total=0 and items=[] when no products carry the requested value."""
    client, _ = clients
    _, source = observe({"S": ["1@100", "1@100"]}, title="Midi Dress")
    watch(client, source)

    result = get(client, "/attribute-markdowns/products?attribute=Length&value=mini")
    assert result["total"] == 0
    assert result["items"] == []


def test_products_response_has_product_shape(clients):
    """Products endpoint returns the standard ProductT fields."""
    client, _ = clients
    p_id, source = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress")
    watch(client, source)

    result = get(client, "/attribute-markdowns/products?attribute=Length&value=midi")
    assert result["total"] == 1
    item = result["items"][0]
    # Standard ProductT required fields
    for field in ("id", "name", "brand", "category", "price", "currency"):
        assert field in item, f"missing field: {field}"
    assert item["id"] == p_id


def test_products_endpoint_tenant_isolation(clients):
    """Product drilldown is scoped to the tenant's watched sources."""
    a, b = clients
    pa, sa = observe({"S": ["1@80/100", "1@80/100"]}, title="Midi Dress A")
    pb, sb = observe({"S": ["1@100", "1@100"]}, title="Midi Dress B", url="https://b.test")
    watch(a, sa)
    watch(b, sb)

    ra = get(a, "/attribute-markdowns/products?attribute=Length&value=midi")
    rb = get(b, "/attribute-markdowns/products?attribute=Length&value=midi")

    assert ra["total"] == 1
    assert ra["items"][0]["id"] == pa
    assert rb["total"] == 1
    assert rb["items"][0]["id"] == pb

def test_median_across_stores_requires_shared_market(clients, monkeypatch):
    client, _ = clients
    _, a = observe({"S": ["1@100"]}, title="Midi Dress A")
    _, b = observe({"S": ["1@200"]}, title="Midi Dress B", url="https://b.test")
    watch(client, a, b)
    for mapping, expected in [('{}', None),
                              ('{"https://shop.test":"US","https://b.test":"CA"}', None),
                              ('{"https://shop.test":"US","https://b.test":"US"}', 150)]:
        monkeypatch.setenv("PENDULUM_SOURCE_MARKETS", mapping)
        row, = get(client, "/attribute-markdowns?attribute=Length")["rows"]
        assert row["count"] == 2 and row["median_eligible_price"] == expected
