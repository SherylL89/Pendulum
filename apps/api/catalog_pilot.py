"""Operator-only, single-page feasibility check. Never persists or publishes a catalog."""
import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlsplit

import collection_policy as policy

MAX_BYTES = 2_000_000


class Scripts(HTMLParser):
    capture = False

    def __init__(self):
        super().__init__()
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        self.capture = tag == "script" and (dict(attrs).get("type") or "").lower() == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.capture = False

    def handle_data(self, data):
        if self.capture:
            self.blocks.append(data)


def many(value):
    return value if isinstance(value, list) else [value]


def products(data):
    for node in many(data):
        if not isinstance(node, dict):
            continue
        kind = many(node.get("@type"))
        if "Product" in kind:
            yield node
        if "ProductGroup" in kind:
            yield from products(node.get("hasVariant"))
        if "@graph" in node:
            yield from products(node["@graph"])


def inspect_page(raw: bytes):
    if len(raw) > MAX_BYTES:
        raise ValueError("Page exceeds pilot size limit")
    parser = Scripts()
    parser.feed(raw.decode("utf-8-sig"))
    parser.close()
    rows, issues, seen = [], [], set()
    for block in parser.blocks:
        try:
            nodes = list(products(json.loads(block)))
        except (ValueError, RecursionError):
            issues.append("invalid_jsonld")
            continue
        for item in nodes:
            offers = many(item.get("offers"))
            if len(offers) != 1 or not isinstance(offers[0], dict) or offers[0].get("@type") != "Offer":
                issues.append("ambiguous_offer")
                continue
            offer = offers[0]
            sku = item.get("sku")
            amount = str(offer.get("price"))
            stock = offer.get("availability")
            if not isinstance(sku, str) or not re.fullmatch(r"[\w.:-]{1,128}", sku):
                issues.append("missing_or_invalid_sku")
            elif sku in seen:
                issues.append("duplicate_sku")
            elif offer.get("priceCurrency") != "USD" or not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", amount) or float(amount) <= 0:
                issues.append("invalid_usd_price")
            elif not isinstance(stock, str) or not re.fullmatch(r"(?:https?://schema\.org/)?(?:InStock|OutOfStock)", stock):
                issues.append("unknown_availability")
            else:
                rows.append(dict(sku=sku, price=amount, currency="USD", available=stock.endswith("InStock")))
                seen.add(sku)
    if not rows:
        issues.append("no_valid_offers")
    return dict(adapter="jsonld" if parser.blocks else "unsupported", complete=False,
                rows=rows, issues=issues, needs_review=bool(issues))


def sample(url):
    if policy.decision(url, "jsonld") != "approved":
        raise PermissionError(policy.PENDING)
    import scraper
    # No cookies from a user, login, link traversal, browser rendering or redirects.
    root = "https://" + urlsplit(url).netloc
    with scraper._new_client() as client:
        client.impersonate = None
        client.max_body_bytes = MAX_BYTES
        http = scraper._PoliteHttp(client, attempts=1)
        http.load_robots(root)
        if not http.allowed(url):
            raise PermissionError("robots.txt disallows this page")
        return read_offer_page(http, url)


def read_offer_page(http, url):
    """Use only after grant and robots checks, sharing pacing across pages."""
    result = http.get(url)
    if result.status_code != 200 or result.headers.get("content-type", "").split(";")[0].lower() != "text/html":
        raise ValueError(f"Expected HTML, received HTTP {result.status_code}")
    return inspect_page(result.content) | {"observed_at": datetime.now(timezone.utc).isoformat()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Exact operator-approved HTTPS product URL")
    args = parser.parse_args()
    try:
        report = sample(args.url)
    except Exception as exc:
        parser.exit(1, f"Pilot stopped ({type(exc).__name__}). Check permissions, robots and page format.\n")
    print(json.dumps(report))
    raise SystemExit(2 if report["needs_review"] else 0)
