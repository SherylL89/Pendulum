"""Collection: one daily observation of every Shopify source, in the v2 schema.

Sources come from SCRAPE_SOURCES and from stores customers added to a watchlist.

Only observed data is written. A source that fails is recorded in source_runs with its
error; nothing is ever synthesized in its place. No LLM, image or embedding work happens
here.

Run manually:  python -m scraper            (one snapshot)
Scheduled:     python -m cli collect       (external cron)
"""

import gzip
import ipaddress
import json
import os
import random
import re
import socket
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

import httpx
from protego import Protego
from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql, sqlite

import derived
from db import SessionLocal
from source_tracking import discover_vendors, record_attempt
from models import ProductV2, RawFeedArchive, Source, SourceRun, Variant, VariantSnapshot

USER_AGENT = "Pendulum/2.0 (+https://pendulum.app)"
PAGE_SIZE = 250
MAX_PAGES = 100                # Shopify serves at most 25,000 products per feed
PAGE_DELAY = (1.0, 2.0)        # seconds between requests to a source
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT = 60
PROBE_TIMEOUT = 10
MAX_PROBE_DELAY = 10           # longest crawl-delay a customer waits out while adding a store
UNKNOWN_CURRENCY = "XXX"       # ISO 4217 "no currency": never guess USD
STATUS_RANK = {"failed": 0, "partial": 1, "success": 2}


# ───────────────────────── configuration ─────────────────────────

def _load_sources() -> list[dict]:
    """SCRAPE_SOURCES='[{"url":"https://brand.com/products.json","currency":"USD"}]'"""
    raw = os.environ.get("SCRAPE_SOURCES", "[]").strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):  # single entry without brackets — accept it
            return [parsed]
        if isinstance(parsed, list):
            return [s for s in parsed if isinstance(s, dict) and s.get("url")]
        print(f"WARNING: SCRAPE_SOURCES must be a JSON list, got {type(parsed).__name__}; ignoring.")
    except json.JSONDecodeError as e:
        print(f"WARNING: SCRAPE_SOURCES is not valid JSON ({e}); ignoring. "
              'Expected: [{"url":"https://.../products.json","currency":"USD"}]')
    return []


SOURCES: list[dict] = _load_sources()


def canonical_url(url: str) -> str:
    """Identity of a source: the store (or collection) URL without the feed suffix or query."""
    parts = urlsplit(url.strip() if "://" in url else f"https://{url.strip()}")
    if not parts.netloc:
        raise ValueError(f"source URL has no host: {url!r}")
    path = parts.path.rstrip("/").removesuffix("/products.json").rstrip("/")
    return f"https://{parts.netloc.lower()}{path}"


# ───────────────────────── fetching ─────────────────────────

@dataclass
class Feed:
    """Everything one fetch produced. `complete` only when an empty page ended the feed."""
    pages: list[bytes] = field(default_factory=list)      # raw bodies, terminating empty page included
    products: list[dict] = field(default_factory=list)    # feed order, deduplicated by product ID
    complete: bool = False
    error: str | None = None
    currency: str | None = None
    robots_checked_at: datetime | None = None


class ForbiddenAddress(ValueError):
    pass


class _PublicTransport(httpx.HTTPTransport):
    """Customers choose the URLs, so never connect into our own network, redirects included.

    Connects to the address it checked, because a second DNS lookup could answer differently."""

    def __init__(self):
        # Pooling is per address, and two stores on one address must not share a TLS session.
        super().__init__(limits=httpx.Limits(max_keepalive_connections=0))

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.url.port not in (None, 80, 443):
            raise ForbiddenAddress(f"port {request.url.port} is not allowed")
        try:
            found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as e:
            raise httpx.ConnectError(f"cannot resolve {host}: {e}", request=request) from e
        addresses = sorted({ipaddress.ip_address(info[4][0]) for info in found}, key=lambda a: (a.version, a))
        for address in addresses:
            if not (getattr(address, "ipv4_mapped", None) or address).is_global:
                raise ForbiddenAddress(f"{host} is not a public address")
        return super().handle_request(httpx.Request(
            request.method, request.url.copy_with(host=str(addresses[0])), headers=request.headers,
            stream=request.stream, extensions={**request.extensions, "sni_hostname": host}))


def _new_client() -> httpx.Client:
    return httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT},
                        transport=_PublicTransport())


class _PoliteHttp:
    """Spaces out requests, retries transient errors, and obeys robots.txt."""

    def __init__(self, client: httpx.Client, attempts: int = MAX_ATTEMPTS):
        self.client = client
        self.attempts = attempts
        self.robots = Protego.parse("")
        self.requested = False

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        for attempt in range(1, self.attempts + 1):
            if self.requested:
                time.sleep(max(random.uniform(*PAGE_DELAY), self.robots.crawl_delay(USER_AGENT) or 0))
            self.requested = True
            wait = 5 * 2 ** (attempt - 1)
            try:
                resp = self.client.get(url, params=params)
            except httpx.TransportError:
                if attempt == self.attempts:
                    raise
            else:
                retry_after = resp.headers.get("retry-after", "")
                if retry_after.isdigit():
                    wait = int(retry_after)
                if (resp.status_code not in RETRY_STATUSES or attempt == self.attempts
                        or wait > MAX_RETRY_WAIT):
                    return resp
            time.sleep(wait)
        raise AssertionError("unreachable")

    def load_robots(self, root: str) -> None:
        """RFC 9309: a missing robots.txt (4xx) allows everything; an unreachable one, nothing."""
        resp = self.get(f"{root}/robots.txt")
        if resp.status_code == 429 or resp.status_code >= 500:
            resp.raise_for_status()
        self.robots = Protego.parse(resp.text if resp.is_success else "")

    def allowed(self, url: str) -> bool:
        return self.robots.can_fetch(url, USER_AGENT)


def _detect_currency(http: _PoliteHttp, root: str) -> str | None:
    """products.json carries no currency; Shopify's /meta.json has the shop's own."""
    url = f"{root}/meta.json"
    if not http.allowed(url):
        return None
    try:
        code = http.get(url).raise_for_status().json()["currency"]
        return code if re.fullmatch(r"[A-Z]{3}", code) else None
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def _fetch_pages(http: _PoliteHttp, feed_url: str, feed: Feed) -> None:
    """Fill `feed` page by page, so whatever was fetched before an error survives it."""
    seen: set = set()
    for page in range(1, MAX_PAGES + 1):
        resp = http.get(feed_url, params={"limit": PAGE_SIZE, "page": page})
        resp.raise_for_status()  # block pages (403/429) must not be parsed as listings
        try:
            products = resp.json()["products"]
        except (ValueError, KeyError, TypeError):
            products = None
        if not isinstance(products, list):  # a password or challenge page is not an empty feed
            raise ValueError(f"page {page} is not a Shopify product feed")
        feed.pages.append(resp.content)

        if not products:
            feed.complete = bool(feed.products)
            feed.error = None if feed.products else "feed returned no products"
            return

        # Products shift between pages when the store edits its catalogue mid-run.
        found_new = False
        for p in products:
            pid = p.get("id") if isinstance(p, dict) else None
            if pid is not None:
                if pid in seen:
                    continue
                seen.add(pid)
                found_new = True
            feed.products.append(p)
        if not found_new:
            raise ValueError(f"page {page} has no new products; the store may be ignoring ?page=")
    feed.error = (f"no empty page within {MAX_PAGES} pages: Shopify's "
                  f"{MAX_PAGES * PAGE_SIZE:,} product cap probably truncated the feed")


def fetch_feed(source_url: str, want_currency: bool) -> Feed:
    """Never raises: a failure is described in `error`, next to any pages already fetched."""
    feed = Feed()
    parts = urlsplit(source_url)
    root, feed_url = f"https://{parts.netloc}", f"{source_url}/products.json"
    try:
        with _new_client() as client:
            http = _PoliteHttp(client)
            http.load_robots(root)
            feed.robots_checked_at = _now()
            if not http.allowed(f"{feed_url}?limit={PAGE_SIZE}&page=1"):
                raise PermissionError("robots.txt disallows the product feed")
            if want_currency:
                feed.currency = _detect_currency(http, root)
            _fetch_pages(http, feed_url, feed)
    except Exception as e:
        feed.error = _describe(e)
    return feed


def probe(source_url: str) -> tuple[str | None, str | None]:
    """Check a store someone wants to track: (why it can't be, or None; its currency, if known)."""
    parts = urlsplit(source_url)
    root, feed_url = f"https://{parts.netloc}", f"{source_url}/products.json"
    try:
        with _new_client() as client:
            client.timeout = PROBE_TIMEOUT
            http = _PoliteHttp(client, attempts=1)
            http.load_robots(root)
            if (not http.allowed(f"{feed_url}?limit={PAGE_SIZE}&page=1")
                    or (http.robots.crawl_delay(USER_AGENT) or 0) > MAX_PROBE_DELAY):
                return "This store doesn’t allow automated tracking.", None
            resp = http.get(feed_url, params={"limit": 1, "page": 1})
            if resp.status_code == 429:
                return "This store is limiting requests right now. Try again in a few minutes.", None
            if resp.status_code in (401, 403):
                return "This store blocks automated tracking.", None
            if resp.status_code >= 500:
                resp.raise_for_status()
            try:
                products = resp.json()["products"] if resp.is_success else None
            except (ValueError, KeyError, TypeError):
                products = None
            if not isinstance(products, list):
                return ("We couldn’t find a Shopify product feed here. We only support Shopify stores. "
                        "If this is one, enter its home page."), None
            if not products:
                return "This store has no public products to track.", None
            return None, _detect_currency(http, root)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return "We couldn’t reach this store. Check the URL or try again later.", None


# ───────────────────────── parsing ─────────────────────────

SUBCATEGORY_TAGS = ("product-subcategory", "subcategory", "product-category", "category")


def _text(value) -> str | None:
    """Feed text, verbatim apart from outer whitespace and NULs (which Postgres rejects)."""
    return (str(value).replace("\x00", "").strip() or None) if value is not None else None


def _money(value) -> Decimal | None:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and 0 <= amount < 10**8 else None  # NUMERIC(10,2)


def _timestamp(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _tagged(tags: list[str], *prefixes: str) -> list[str]:
    """Pull values from tag dialects: 'color-family GREEN', 'color: Orange', 'category:Dresses'."""
    out = []
    for t in tags:
        for p in prefixes:
            m = re.match(rf"^{p}[-: ]\s*(.+)$", t, re.I)
            if m:
                out.append(m.group(1).strip())
                break
    return out


def _option_keys(product: dict, name_pattern: str) -> list[str]:
    """Which variant fields hold an option, e.g. options:[{name:'Size', position:2}] → ['option2']."""
    keys = []
    for i, opt in enumerate(product.get("options") or [], start=1):
        name = opt.get("name") if isinstance(opt, dict) else opt
        if re.search(name_pattern, str(name or ""), re.I):
            keys.append(f"option{(isinstance(opt, dict) and opt.get('position')) or i}")
    return keys


def discount_pct(price: Decimal, compare_at_price: Decimal | None) -> float:
    """Markdown depth of one variant against its own list price. 0 = full price."""
    if not compare_at_price or compare_at_price <= price:
        return 0.0
    return round(float((compare_at_price - price) / compare_at_price * 100), 1)


def _parse_variants(product: dict, tags: list[str]) -> list[dict]:
    size_keys = _option_keys(product, r"\bsize\b")
    color_keys = _option_keys(product, r"\bcolou?r\b")
    # A colour tag describes the whole product, so it only identifies a variant's
    # colour when there is one and the variants themselves don't say.
    tag_colors = _tagged(tags, "colou?r-family", "colou?r")
    tag_color = tag_colors[0] if len(tag_colors) == 1 and not color_keys else None

    variants: dict[str, dict] = {}
    for v in product.get("variants") or []:
        if not isinstance(v, dict):
            continue
        external_id, price, available = _text(v.get("id")), _money(v.get("price")), v.get("available")
        # Defaulting a missing price or availability would invent a price drop or a sellout.
        if external_id is None or price is None or not isinstance(available, bool):
            continue
        compare_at = _money(v.get("compare_at_price")) or None  # some stores send "0.00" for none

        def option(keys: list[str]) -> str | None:  # "34 / B" for band size + cup size
            return " / ".join(filter(None, (_text(v.get(k)) for k in keys))) or None

        variants.setdefault(external_id, {
            "external_id": external_id,
            "size": option(size_keys),
            "color": option(color_keys) or tag_color,
            "sku": _text(v.get("sku")),
            "available": available,
            "price": price,
            "compare_at_price": compare_at,
            "discount_pct": discount_pct(price, compare_at),
        })
    return list(variants.values())


def _image_url(product: dict) -> str | None:
    images = product.get("images") or [product.get("image")]
    return _text(images[0].get("src")) if isinstance(images[0], dict) else None


def parse_shopify(products: list[dict]) -> list[dict]:
    """Shopify products → records shaped like the v2 products table, each with its `variants`.

    Pass the products of every page together: feed_position is the index in that list.
    Products without an ID, a title or any usable variant are left out.
    """
    items = []
    for position, p in enumerate(products):
        if not isinstance(p, dict):
            continue
        tags = p.get("tags") or []
        tags = [str(t).strip() for t in (tags if isinstance(tags, list) else str(tags).split(","))]
        external_id, title, variants = _text(p.get("id")), _text(p.get("title")), _parse_variants(p, tags)
        if external_id is None or title is None or not variants:
            continue
        category = next((vals[0] for prefix in SUBCATEGORY_TAGS if (vals := _tagged(tags, prefix))), None)
        items.append({
            "external_id": external_id,
            "handle": _text(p.get("handle")),
            "vendor": _text(p.get("vendor")),
            "title": title,
            "published_at": _timestamp(p.get("published_at")),
            "created_at_source": _timestamp(p.get("created_at")),
            "image_url": _image_url(p),
            "raw_category": category or _text(p.get("product_type")),
            "feed_position": position,
            "variants": variants,
        })
    return items


def _skipped_note(feed: Feed, items: list[dict]) -> str | None:
    raw_variants = sum(len(p.get("variants") or []) for p in feed.products if isinstance(p, dict))
    products = len(feed.products) - len(items)
    variants = raw_variants - sum(len(i["variants"]) for i in items)
    if not products and not variants:
        return None
    return f"skipped {products} products and {variants} variants with missing or invalid fields"


# ───────────────────────── storing ─────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _describe(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"[:1000]


def _upsert(db, model, keys: tuple[str, ...], rows: list[dict], keep: tuple[str, ...] = ()) -> dict:
    """Bulk upsert on a unique key. `keep` columns are set on insert only. Returns {key: id}."""
    table = model.__table__
    dialect = postgresql if db.get_bind().dialect.name == "postgresql" else sqlite
    stmt = dialect.insert(table)
    stmt = stmt.on_conflict_do_update(
        index_elements=keys,
        set_={c: stmt.excluded[c] for c in rows[0] if c not in keys + keep},
    ).returning(table.c.id, *(table.c[k] for k in keys))
    return {tuple(row[1:]): row[0] for row in db.execute(stmt, rows)}


def _ensure_source(cfg: dict) -> tuple[int, str, str, str]:
    """Create the source on first sight. Returns (id, platform, status, currency)."""
    url = canonical_url(cfg["url"])
    is_feed = urlsplit(cfg["url"]).path.rstrip("/").endswith("/products.json")
    platform = cfg.get("platform") or ("shopify" if is_feed else "html")
    currency = str(cfg.get("currency") or "").strip().upper()
    with SessionLocal() as db:
        source = db.scalar(select(Source).filter_by(canonical_url=url))
        if source is None:
            source = Source(canonical_url=url, platform=platform, currency=currency or UNKNOWN_CURRENCY)
            db.add(source)
        elif currency and source.currency == UNKNOWN_CURRENCY:
            source.currency = currency
        elif currency and source.currency != currency:
            # Stored prices are in the old currency; relabelling them is a human decision.
            print(f"WARNING: {url} is configured as {currency} but stored as {source.currency}; "
                  f"keeping {source.currency}")
        db.commit()
        return source.id, source.platform, source.status, source.currency


def _archive(source_id: int, feed: Feed, started_at: datetime) -> None:
    """Keep the raw pages as one gzipped JSON array. Committed before parsing, so a parser
    bug never costs a day of history. Every fetch is kept, including same-day retries; a
    complete one ends with an empty page."""
    with SessionLocal() as db:
        db.add(RawFeedArchive(
            source_id=source_id, observed_on=started_at.date(), pages=len(feed.pages),
            bytes_raw=sum(map(len, feed.pages)),
            response_body=gzip.compress(b"[" + b",".join(feed.pages) + b"]"),
        ))
        db.commit()


def _write_items(db, source_id: int, run: SourceRun, items: list[dict], seen_at: datetime) -> None:
    seen = {"first_seen_at": seen_at, "last_seen_at": seen_at}
    product_ids = _upsert(db, ProductV2, ("source_id", "external_id"), [
        {"source_id": source_id, **seen,
         **{k: v for k, v in item.items() if k not in ("variants", "feed_position")}}
        for item in items
    ], keep=("first_seen_at",))

    observed = [(product_ids[source_id, item["external_id"]], item["feed_position"], v)
                for item in items for v in item["variants"]]
    variant_ids = _upsert(db, Variant, ("product_id", "external_id"), [
        {"product_id": pid, **seen, **{k: v[k] for k in ("external_id", "size", "color", "sku")}}
        for pid, _, v in observed
    ], keep=("first_seen_at",))

    _upsert(db, VariantSnapshot, ("variant_id", "observed_on"), [
        {"variant_id": variant_ids[pid, v["external_id"]], "run_id": run.id,
         "observed_on": run.observed_on, "feed_position": position,
         **{k: v[k] for k in ("available", "price", "compare_at_price")}}
        for pid, position, v in observed
    ])


def _store(source_id: int, feed: Feed, started_at: datetime) -> dict:
    """Write one source's run, products, variants and snapshots in a single transaction.

    There is one run per source per day. A retry that did worse than the run already
    recorded changes nothing: neither the run nor its snapshots.
    """
    items = parse_shopify(feed.products)
    status = "failed" if not items else "success" if feed.complete else "partial"
    error = "; ".join(filter(None, (feed.error, _skipped_note(feed, items)))) or None
    result = {"status": status, "complete": status == "success", "items": len(items),
              "pages": len(feed.pages), "error": error, "kept_earlier_run": False}

    with SessionLocal() as db:
        # The row lock serialises overlapping runs of a source (cron plus manual trigger).
        source = db.scalars(select(Source).filter_by(id=source_id).with_for_update()).one()

        record_attempt(source, status, _now())
        if source.platform == "shopify" and feed.products:
            discover_vendors(db, source.id, (p.get("vendor") for p in feed.products if isinstance(p, dict)))
        if feed.robots_checked_at:
            source.robots_txt_checked_at = feed.robots_checked_at
        if feed.currency and source.currency == UNKNOWN_CURRENCY:
            source.currency = feed.currency

        run = db.scalar(select(SourceRun).filter_by(source_id=source_id, observed_on=started_at.date()))
        if run and STATUS_RANK[status] < STATUS_RANK[run.status]:
            db.commit()
            return result | {"items": 0, "kept_earlier_run": True}
        if run is None:
            run = SourceRun(source_id=source_id, observed_on=started_at.date())
            db.add(run)
        elif status == "success":
            # A complete run replaces the day; leftovers would pass as part of it.
            db.execute(delete(VariantSnapshot).where(VariantSnapshot.run_id == run.id))
        run.started_at, run.completed_at = started_at, _now()
        run.status, run.complete, run.error_message = status, status == "success", error
        run.pages_fetched, run.items_found, run.items_upserted = (
            len(feed.pages), len(feed.products), len(items))
        db.flush()
        if items:
            _write_items(db, source_id, run, items, started_at)
        db.commit()
    return result


# ───────────────────────── orchestration ─────────────────────────

def _collect(cfg: dict) -> dict:
    started_at = _now()
    source_id, platform, status, currency = _ensure_source(cfg)
    if status != "active":
        return {"status": "skipped", "complete": False, "items": 0, "pages": 0,
                "error": f"source is {status}", "kept_earlier_run": False}
    if platform != "shopify":
        # Without product and variant IDs there is nothing stable to key history on.
        return _store(source_id, Feed(error=f"unsupported platform {platform!r}: only Shopify "
                                            "/products.json feeds can be collected"), started_at)

    feed = fetch_feed(canonical_url(cfg["url"]), want_currency=currency == UNKNOWN_CURRENCY)
    if currency == UNKNOWN_CURRENCY and not feed.currency:
        print(f"WARNING: currency of {cfg['url']} is unknown; set \"currency\" in SCRAPE_SOURCES")
    try:
        if feed.pages:
            _archive(source_id, feed, started_at)
        return _store(source_id, feed, started_at)
    except Exception as e:
        return _store(source_id, Feed(pages=feed.pages, error=f"could not store feed: {_describe(e)}"),
                      started_at)


def _registered_sources() -> list[dict]:
    """Active stores already in the database, including those customers added."""
    try:
        with SessionLocal() as db:
            return [{"url": f"{url}/products.json"} for url in db.scalars(
                select(Source.canonical_url).filter_by(status="active", platform="shopify").order_by(Source.id))]
    except Exception as e:
        print(f"ERROR: could not list registered sources: {_describe(e)}")
        return []


def snapshot() -> dict:
    """One collection run. Each source is fetched and committed on its own, so a failure
    never affects the others."""
    results, seen = [], set()
    sources = SOURCES + _registered_sources()  # configuration first: it can carry a currency
    if not sources:
        print("ERROR: collection failed: no SCRAPE_SOURCES configured and no stores registered")
    for cfg in sources:
        try:
            url = canonical_url(cfg["url"])
            if url in seen:
                continue
            seen.add(url)
            result = _collect(cfg)
        except Exception as e:  # bad URL, or the database itself is unavailable
            result = {"status": "failed", "complete": False, "items": 0, "pages": 0,
                      "error": _describe(e), "kept_earlier_run": False}
        results.append({"url": cfg["url"], **result})
        print(f"{'INFO' if result['complete'] else 'ERROR'}: source run: {json.dumps(results[-1])}")

    items = sum(r["items"] for r in results)
    failures = [r for r in results if r["status"] in ("failed", "partial")]
    mode = "live" if items else "failed"
    print(f"Collection finished: mode={mode} items={items} sources_not_complete={len(failures)}/{len(results)}")
    return {"mode": mode, "items": items, "date": str(_now().date()),
            "sources": results, "failures": failures, "derived_refreshed": derived.refresh()}


if __name__ == "__main__":
    print(snapshot())
