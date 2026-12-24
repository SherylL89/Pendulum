"""Shopify validation, vendor discovery and admin reporting."""
import asyncio
import ipaddress
import json
import re
import socket
import unicodedata
from urllib.parse import urlsplit

from curl_cffi import CurlOpt
from curl_cffi.curl import CURL_WRITEFUNC_ERROR
from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException
from fastapi import APIRouter, Depends, HTTPException
from protego import Protego
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import SessionLocal, get_db
from models import DiscoveryCandidate, ProductV2, Source
import collection_policy as policy
from scraper import PAGE_SIZE, USER_AGENT, _resolve_entry
from source_tracking import discover_vendors

router = APIRouter()
TIMEOUT = 10
UNSUPPORTED = dict(trackable=False, platform="unknown", store_name=None, product_count=None,
                   currency=None, reason="not supported")


class StoreURL(BaseModel):
    url: str = Field(max_length=2048)


def _hostname(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url if "://" in url else "https://" + url)
    if (parts.scheme not in ("http", "https") or parts.username is not None
            or parts.port not in (None, 80, 443) or not parts.hostname):
        raise ValueError
    host = parts.hostname.rstrip(".").encode("idna").decode()
    if "." not in host or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                  for label in host.split(".")):
        raise ValueError
    return host


def store_url(url: str) -> str:
    """Source identity: the shop, or the localized shop or collection the URL is inside."""
    url = url.strip()
    host = _hostname(url)  # ValueError if it is not a public web address
    path = urlsplit(url if "://" in url else "https://" + url).path
    scope = re.match(r"(?:/[a-z]{2}(?:-[a-z]{2})?(?=/|$))?(?:/collections/[\w%-]+(?=/|$))?", path, re.I)
    return f"https://{host}{scope[0]}"


async def _public_ip(host):
    records = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(row[4][0]) for row in records]
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise ValueError
    return str(min(addresses, key=lambda ip: ip.version))


async def _get(client, host, path):
    data = bytearray()

    def receive(chunk):
        if len(data) + len(chunk) > 2_000_000:
            return CURL_WRITEFUNC_ERROR
        data.extend(chunk)
        return len(chunk)

    response = await client.get("https://" + host + path, content_callback=receive,
                                accept_encoding="identity")
    return response.status_code, data, response.headers.get("location")


async def _probe(host, scope, deadline):
    permission = policy.decision("https://" + host + scope)
    if permission == "hold":
        return UNSUPPORTED | {"reason": policy.PENDING}
    ip = await _public_ip(host)
    root = "https://" + host
    async with AsyncSession(impersonate="chrome" if permission == "legacy" else None, timeout=TIMEOUT, trust_env=False,
                            allow_redirects=False, headers={"User-Agent": USER_AGENT},
                            curl_options={CurlOpt.PROXY: "", CurlOpt.RESOLVE: [
                                _resolve_entry(host, 443, ip)]}) as client:
        status, raw, location = await _get(client, host, "/robots.txt")
        if status in (301, 302, 307, 308) and location:
            return _redirect(host, location, "/robots.txt")
        if status not in (200, 404, 410):
            return UNSUPPORTED | {"reason": "robots.txt unavailable"}
        robots = Protego.parse(raw.decode(errors="replace") if status == 200 else "")
        delay = robots.crawl_delay(USER_AGENT) or 0
        path = scope + "/products.json?limit=1"
        if (not robots.can_fetch(root + path, USER_AGENT)
                or not robots.can_fetch(f"{root}{scope}/products.json?limit={PAGE_SIZE}&page=1", USER_AGENT)  # collection
                or 0 < TIMEOUT <= delay):
            return UNSUPPORTED | {"reason": "robots.txt disallows the product feed"}
        await asyncio.sleep(delay)
        status, raw, location = await _get(client, host, path)
        if status in (301, 302, 307, 308) and location:
            return _redirect(host, location, path)
        if status == 429 or status >= 500:
            return UNSUPPORTED | {"reason": "feed unavailable"}
        if status in (401, 403):
            return UNSUPPORTED | {"reason": "access denied"}
        if status != 200:
            return UNSUPPORTED
        feed = json.loads(raw)
        products = feed.get("products") if isinstance(feed, dict) else None
        if products == []:
            return UNSUPPORTED | {"reason": "no public products"}
        if (not isinstance(products, list) or not isinstance(products[0], dict)
                or not products[0].get("id")):
            return UNSUPPORTED

        result = UNSUPPORTED | dict(trackable=True, platform="shopify", reason=None)
        if robots.can_fetch(root + "/meta.json", USER_AGENT):
            try:
                # Slow optional metadata must not invalidate an already confirmed feed.
                async with asyncio.timeout_at(deadline - 0.05):
                    await asyncio.sleep(delay)
                    status, raw, _ = await _get(client, host, "/meta.json")
                meta = json.loads(raw) if status == 200 else None
                if isinstance(meta, dict):
                    name = meta.get("name") or meta.get("shop_name")
                    count = meta.get("product_count", meta.get("products_count"))
                    code = meta.get("currency")
                    if isinstance(name, str):
                        result["store_name"] = name.strip() or None
                    if re.fullmatch(r"[0-9]{1,12}", str(count)):
                        result["product_count"] = int(count)
                    if isinstance(code, str) and re.fullmatch("[A-Za-z]{3}", code):
                        result["currency"] = code.upper()
            except (TimeoutError, ValueError, RequestException, RecursionError):
                pass
        return result


def _redirect(host, location, path):
    # Allow only the store's www alias. Restart at robots.txt on the new origin.
    alias = host[4:] if host.startswith("www.") else "www." + host
    return alias if location == "https://" + alias + path else UNSUPPORTED


async def validate_url(url: str) -> dict:
    try:
        deadline = asyncio.get_running_loop().time() + TIMEOUT
        async with asyncio.timeout_at(deadline):
            host, scope = _hostname(url), urlsplit(store_url(url)).path
            result = await _probe(host, scope, deadline)
            if isinstance(result, str):
                result = await _probe(result, scope, deadline)
            return result if isinstance(result, dict) else UNSUPPORTED
    except TimeoutError:
        return UNSUPPORTED | {"reason": "timeout"}
    except socket.gaierror as exc:
        return UNSUPPORTED if exc.errno == socket.EAI_NONAME else UNSUPPORTED | {"reason": "DNS unavailable"}
    except (RequestException, OSError):
        return UNSUPPORTED | {"reason": "connection failed"}
    except (ValueError, RecursionError):
        return UNSUPPORTED


@router.post("/sources/validate")
async def validate(body: StoreURL):
    return await validate_url(body.url)


@router.get("/sources/health")
def health(db: Session = Depends(get_db)):
    return db.execute(select(Source.id, Source.canonical_url, Source.platform, Source.status,
                             Source.consecutive_failures, Source.last_success, Source.last_failure,
                             Source.blocked_since).order_by(Source.id)).mappings().all()


@router.get("/discovery/candidates")
def candidates(db: Session = Depends(get_db)):
    return db.scalars(select(DiscoveryCandidate).order_by(DiscoveryCandidate.id)).all()


def discover():
    added = 0
    with SessionLocal() as db:
        ids = db.scalars(select(Source.id).filter_by(status="active", platform="shopify")).all()
        for sid in ids:
            source = db.scalar(select(Source).filter_by(id=sid, status="active").with_for_update())
            if source:
                vendors = db.scalars(select(ProductV2.vendor).filter_by(source_id=sid).distinct())
                added += discover_vendors(db, sid, vendors)
            db.commit()
    return {"status": "success", "sources": len(ids), "added": added}


def _slug(name):
    ascii_name = unicodedata.normalize("NFKD", name.casefold()).encode("ascii", "ignore").decode()
    return re.sub("[^a-z0-9]", "", ascii_name)


def probe_candidate(candidate_id, db, url=None):
    candidate = db.get(DiscoveryCandidate, candidate_id)
    if not candidate:
        raise HTTPException(404, "Candidate not found")
    guessed = url is None
    if guessed:
        slug = _slug(candidate.vendor_key)
        url = f"https://{slug}.com" if slug else ""
    db.commit()  # release the connection before waiting on a third-party store
    result = asyncio.run(validate_url(url))
    candidate.reason = result["reason"]
    candidate.store_url = "https://" + _hostname(url) if result["trackable"] else None
    if guessed and result["trackable"] and _slug(result["store_name"] or "") != slug:
        candidate.status = "probed"
        candidate.reason = "Verify the guessed domain against the vendor name"
    elif result["trackable"]:
        candidate.status = "trackable"
    else:
        candidate.status = "not_found" if result["reason"] == "not supported" else "probed"
    db.commit()
    db.refresh(candidate)
    return candidate


@router.post("/discovery/candidates/{id}/probe")
def probe(id: int, body: StoreURL | None = None, db: Session = Depends(get_db)):
    return probe_candidate(id, db, body.url if body else None)


def probe_pending():
    with SessionLocal() as db:
        ids = db.scalars(select(DiscoveryCandidate.id).filter_by(status="pending")
                         .order_by(DiscoveryCandidate.id)).all()
        counts = {"trackable": 0, "not_found": 0, "probed": 0}
        for cid in ids:
            counts[probe_candidate(cid, db).status] += 1
    return {"status": "success", **counts}
