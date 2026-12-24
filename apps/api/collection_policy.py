"""Operator decisions, never supplied by watchlist users or inferred from HTTP success."""
import json
import os
import re
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

# US storefront review. Keep other regions on hold until separately reviewed.
HOLDS = ("meshki.us", "hm.com", "stories.com", "zara.com", "anthropologie.com", "urbanoutfitters.com")
PENDING = "collection permission pending"


def decision(url: str, method: str = "shopify") -> str:
    """Each approval covers an exact Shopify store/scope or one JSON-LD product URL."""
    try:
        p = urlsplit(url)
        host = (p.hostname or "").rstrip(".")
        if (p.scheme != "https" or not re.fullmatch("[a-z0-9.-]+", host)
                or p.netloc != host or p.query or p.fragment or p.path.startswith("//")
                or any(x in p.path for x in ("%", "\\", "/.", ";"))
                or any(ord(c) <= 32 for c in url)):
            return "hold"
        if any(host == domain or host.endswith("." + domain) for domain in HOLDS):
            return "hold"
        raw = os.environ.get("PENDULUM_COLLECTION_GRANTS")
        if raw is None:
            return "legacy" if method == "shopify" else "hold"
        grants = json.loads(raw)
        if not isinstance(grants, dict) or method not in ("shopify", "jsonld"):
            return "hold"
        entry = grants.get(url)
        required = ("automated_access", "commercial_analysis")
        if method == "shopify":
            required += ("raw_archive", "history", "shared_catalog", "customer_display")
        if (isinstance(entry, dict) and entry.get("method") == method
                and isinstance(entry.get("reference"), str) and entry["reference"].strip()
                and all(entry.get(field) is True for field in required)
                and date.fromisoformat(entry["through"]) >= datetime.now(timezone.utc).date()):
            return "approved"
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    return "hold"
