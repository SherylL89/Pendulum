import asyncio
from unittest.mock import AsyncMock

from curl_cffi import CurlOpt
from curl_cffi.requests import AsyncSession
import pytest

from test_scraper import response_for


@pytest.fixture
def store(monkeypatch):
    import discovery

    requests = []
    routes = {
        "/robots.txt": response_for(404),
        "/products.json?limit=1": response_for(200, payload={"products": [{"id": 1}]}),
        "/meta.json": response_for(200, payload={"name": "Shop", "products_count": 12, "currency": "GBP"}),
    }

    async def respond(client, url, *, content_callback, accept_encoding):
        assert client.curl_options[CurlOpt.RESOLVE] == ["shop.test:443:1.1.1.1"]
        assert client.impersonate == "chrome" and not client.allow_redirects
        assert client.headers["user-agent"] == discovery.USER_AGENT
        assert url.startswith("https://shop.test/")
        requests.append(url.removeprefix("https://shop.test"))
        response = routes[requests[-1]]
        content_callback(response.content)
        return response

    monkeypatch.setattr(discovery, "_public_ip", AsyncMock(return_value="1.1.1.1"))
    monkeypatch.setattr(AsyncSession, "get", respond)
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
    routes["/robots.txt"] = response_for(200, text="User-agent: *\nDisallow: /products")
    assert not validate()["trackable"]
    assert requests == ["/robots.txt"]
    routes["/robots.txt"] = response_for(200, text="User-agent: *\nDisallow: /meta")
    assert validate()["currency"] is None
    assert "/meta.json" not in requests


def test_html_redirect_and_timeout(store, monkeypatch):
    import discovery
    routes, requests = store
    for response in (response_for(200, text="<html>"),
                     response_for(302, headers={"location": "https://127.0.0.1/"})):
        routes["/products.json?limit=1"] = response
        assert validate() == discovery.UNSUPPORTED
    monkeypatch.setattr(discovery, "TIMEOUT", 0)
    assert validate()["reason"] == "timeout"


def test_rejects_local_addresses(monkeypatch):
    import discovery
    monkeypatch.setattr(discovery, "_get", AsyncMock(side_effect=AssertionError))
    for url in ("127.0.0.1", "https://user@shop.test", "https://[::1]", "file:///etc", "10.1.2.3"):
        assert asyncio.run(discovery.validate_url(url)) == discovery.UNSUPPORTED
