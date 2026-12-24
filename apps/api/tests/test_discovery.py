import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest


@pytest.fixture
def store(monkeypatch):
    import discovery

    requests = []
    routes = {
        "/robots.txt": httpx.Response(404),
        "/products.json?limit=1": httpx.Response(200, json={"products": [{"id": 1}]}),
        "/meta.json": httpx.Response(200, json={"name": "Shop", "products_count": 12, "currency": "GBP"}),
    }

    def respond(request):
        assert request.url.host == "1.1.1.1"
        assert request.headers["host"] == request.extensions["sni_hostname"] == "shop.test"
        requests.append(request.url.raw_path.decode())
        return routes[requests[-1]]

    client = httpx.AsyncClient
    monkeypatch.setattr(discovery, "_public_ip", AsyncMock(return_value="1.1.1.1"))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    return routes, requests


def validate():
    from discovery import validate_url
    return asyncio.run(validate_url("http://shop.test/path?q=1"))


def test_shopify_metadata(store):
    routes, requests = store
    assert validate() == dict(trackable=True, platform="shopify", store_name="Shop",
                              product_count=12, currency="GBP", reason=None)
    assert requests == list(routes)


def test_robots(store):
    routes, requests = store
    routes["/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /products")
    assert not validate()["trackable"]
    assert requests == ["/robots.txt"]
    routes["/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /meta")
    assert validate()["currency"] is None
    assert "/meta.json" not in requests


def test_html_redirect_and_timeout(store, monkeypatch):
    import discovery
    routes, requests = store
    for response in (httpx.Response(200, text="<html>"),
                     httpx.Response(302, headers={"location": "https://127.0.0.1/"})):
        routes["/products.json?limit=1"] = response
        assert validate() == discovery.UNSUPPORTED
    monkeypatch.setattr(discovery, "TIMEOUT", 0)
    assert validate()["reason"] == "timeout"


def test_rejects_local_addresses(monkeypatch):
    import discovery
    monkeypatch.setattr(discovery, "_get", AsyncMock(side_effect=AssertionError))
    for url in ("127.0.0.1", "https://user@shop.test", "https://[::1]", "file:///etc", "10.1.2.3"):
        assert asyncio.run(discovery.validate_url(url)) == discovery.UNSUPPORTED
