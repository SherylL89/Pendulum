import asyncio
import json
import pytest
from test_scraper import Store, run, schema, clean, response_for, product
from test_1b_collection import _signup, _add_source_to_watchlist
import discovery
import scraper
from collection_policy import decision, HOLDS, PENDING

URL = "https://shop.test"
ENV = "PENDULUM_COLLECTION_GRANTS"


@pytest.mark.parametrize("domain", HOLDS)
def test_no_requests_to_held_domains(domain, monkeypatch):
    url = "https://www." + domain
    monkeypatch.setattr(discovery, "_public_ip", lambda *_: pytest.fail("DNS attempted"))
    monkeypatch.setattr(scraper, "_new_client", lambda: pytest.fail("fetch attempted"))
    assert asyncio.run(discovery.validate_url(url))["reason"] == PENDING
    assert scraper.fetch_feed(url, True).error == PENDING
    assert scraper._collect({"url": url + "/products.json"})["status"] == "skipped"


def test_exact_permissions(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert decision(URL) == "legacy"
    assert decision(URL, "jsonld") == "hold"
    grant = dict(method="shopify", through="2099-01-01", reference="test", automated_access=True,
                 commercial_analysis=True, raw_archive=True, customer_display=True, history=True, shared_catalog=True)
    monkeypatch.setenv(ENV, json.dumps({URL: grant}))
    assert decision(URL) == "approved"
    assert decision(URL + "/collections/sale") == decision(URL, "jsonld") == "hold"
    for value in ("", "{}", "{", "null", "[]", *[json.dumps({URL: grant | patch}) for patch in
                       (dict(through="2001-01-01"), dict(reference=""), dict(history="true"), dict(shared_catalog=False))]):
        monkeypatch.setenv(ENV, value)
        assert decision(URL) == "hold"


def test_hold_visible_and_preserved(schema, clean, monkeypatch):
    client = _signup()
    sid = _add_source_to_watchlist(client, "https://www.meshki.us")
    monkeypatch.setattr(scraper, "_collect", lambda *_: pytest.fail("attempted"))
    assert client.post(f"/watchlists/refresh/{sid}").status_code == 403
    assert client.post("/watchlists/refresh").status_code == 422
    row = client.get("/watchlists").json()[0]["sources"][0]
    assert row["collection_policy"] == "hold" and row["id"] == sid and not row["last_run"]


def test_robots_denied_and_later_page(run, schema, clean):
    denied = Store([product(1)], robots=response_for(403))
    run(denied)
    assert [r.url.path for r in denied.requests] == ["/robots.txt"]
    partial = Store([product(1)], robots="User-agent: *\nDisallow: /*page=2")
    run(partial)
    assert [r.params["page"] for r in partial.requests if r.url.path == "/products.json"] == [1]


def page(*products):
    payload = {"@graph": [{"@type": "ProductGroup", "hasVariant": list(products)}]}
    return ('<script type="application/ld+json">' + json.dumps(payload) + '</script>').encode()


OFFER = {"@type": "Offer", "price": "90.00", "priceCurrency": "USD", "availability": "https://schema.org/OutOfStock"}
ITEM = {"@type": "Product", "sku": "D12-S", "offers": OFFER, "review": "private", "image": "secret"}


def test_pilot_minimizes_and_flags():
    from catalog_pilot import inspect_page
    result = inspect_page(page(ITEM, ITEM, ITEM | {"sku": "D13", "offers": OFFER | {"priceCurrency": "AUD"}},
                               ITEM | {"sku": "D14", "offers": OFFER | {"availability": "PreOrder"}},
                               ITEM | {"offers": [OFFER, OFFER]}))
    assert result["rows"] == [dict(sku="D12-S", price="90.00", currency="USD", available=False)]
    assert result["issues"] == ["duplicate_sku", "invalid_usd_price", "unknown_availability", "ambiguous_offer"]
    assert result["needs_review"] and not result["complete"]
    assert inspect_page(b'<script type="application/ld+json">bad</script>')["needs_review"]
    with pytest.raises(ValueError):
        inspect_page(b"x" * 2_000_001)


@pytest.mark.parametrize("status", [200, 403, 429, 302])
def test_operator_only_pilot(monkeypatch, status):
    from catalog_pilot import sample
    requests = []
    url = URL + "/item"
    def fake_get(client, target, **kw):
        requests.append(target)
        robots = target.endswith("/robots.txt")
        kw["content_callback"](b"" if robots else page(ITEM))
        return response_for(404 if robots else status, headers={"content-type": "text/html", "location": URL})
    monkeypatch.setattr(scraper.Session, "get", fake_get)
    monkeypatch.setattr(scraper.socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("8.8.8.8", 0))])
    monkeypatch.setattr(scraper.time, "sleep", lambda _: None)
    monkeypatch.setenv(ENV, json.dumps({url: dict(method="jsonld", reference="demo",
        through="2099-01-01", automated_access=True, commercial_analysis=True)}))
    with pytest.raises(PermissionError):
        sample(url + "/different")
    assert not requests
    if status == 200:
        assert sample(url)["rows"][0]["price"] == "90.00"
    else:
        with pytest.raises((PermissionError, ValueError)):
            sample(url)
    assert requests == [URL + "/robots.txt", url]


def test_mixed_watchlist_skips_held_store(schema, clean, monkeypatch):
    client = _signup()
    _add_source_to_watchlist(client, "https://www.meshki.us")
    _add_source_to_watchlist(client, URL)
    called = []
    def collect(cfg):
        called.append(cfg["url"])
        return dict(complete=False, items=0)
    monkeypatch.setattr(scraper, "_collect", collect)
    assert client.post("/watchlists/refresh").json()["total"] == 1
    assert called == [URL + "/products.json"]
