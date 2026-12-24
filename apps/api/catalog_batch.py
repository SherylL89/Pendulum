"""Operator pilot. One US retailer, one date, no shared catalog writes."""
import argparse
from collections import Counter
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
from io import StringIO
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import catalog_pilot
import collection_policy as policy

ACTIONS = {
    "ambiguous_offer": "Review variant to offer mapping. Exclude price ranges.",
    "invalid_usd_price": "Check the US market, currency and conditional offers.",
    "duplicate_sku": "Check variant identifiers and overlapping pages.",
    "missing_or_invalid_sku": "Request a stable variant identifier.",
    "unknown_availability": "Review stock labels. Preserve unknown states.",
    "no_valid_offers": "Check the structured data template against an approved sample.",
    "invalid_jsonld": "Validate the JSON-LD structure on an authorized local fixture.",
    "unexpected_sku": "Reconcile the reference catalog and store scope.",
    "missing_sku": "Check page coverage. Missing variants cannot establish sellouts.",
    "price_mismatch": "Check price timestamps, currency and promotion conditions.",
    "stock_mismatch": "Check observation time and preorder handling.",
    "collection_stopped": "Review permissions, robots, response format and server status before resuming.",
    "date_changed": "Repeat within one UTC date.",
    "invalid_supplier_row": "Check the supplier's field mapping, stock codes and USD amounts.",
}


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._:-]{0,95}", value)


def money(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", value) and Decimal(value) > 0


def supplier(text, columns=None):
    """Merchant item-group feed, flattened to one unconditional price per SKU."""
    reader = csv.DictReader(StringIO(text, newline=""))
    fields = ["item_group_id", "id", "price", "availability"]
    names = reader.fieldnames or []
    mapping = {key: key for key in fields} if columns is None else columns
    if (not isinstance(mapping, dict) or set(mapping) != set(fields)
            or not all(isinstance(value, str) and value.strip() for value in mapping.values())
            or len(set(mapping.values())) != 4 or len(names) != 4 or set(mapping.values()) != set(names)):
        raise ValueError("Map exactly four distinct item group, SKU, price and availability columns")
    rows, issues = [], []
    for i, row in enumerate(reader):
        if i >= 10000:
            raise ValueError("Limit the file to 10,000 rows")
        if None in row:
            issues.append("invalid_supplier_row")
            continue
        row = {key: row[col] for key, col in mapping.items()}
        price, _, currency = (row["price"] or "").partition(" ")
        if (not identifier(row["item_group_id"]) or not identifier(row["id"])
                or not money(price) or currency != "USD" or row["availability"] not in ("in_stock", "out_of_stock")):
            issues.append("invalid_supplier_row")
            continue
        rows.append(dict(product=row["item_group_id"], sku=row["id"], price=price,
                         available=row["availability"] == "in_stock"))
    return rows, issues


def crawl(pages):
    """Preflight every URL, then use one paced client and a single robots check."""
    if not isinstance(pages, dict) or not 1 <= len(pages) <= 100:
        raise ValueError("Supply one to 100 exact product URLs")
    for url, style in pages.items():
        if not identifier(style) or policy.decision(url, "jsonld") != "approved":
            raise PermissionError(policy.PENDING)
    origins = {urlsplit(u).netloc for u in pages}
    if len(origins) != 1:
        raise ValueError("Use one origin per batch")
    import scraper
    rows, issues = [], []
    with scraper._new_client() as client:
        client.impersonate = None
        client.max_body_bytes = catalog_pilot.MAX_BYTES
        http = scraper._PoliteHttp(client, attempts=1)
        try:
            http.load_robots("https://" + origins.pop())
            if not all(http.allowed(url) for url in pages):
                raise PermissionError(policy.PENDING)
            for url, style in pages.items():
                if policy.decision(url, "jsonld") != "approved":
                    raise PermissionError(policy.PENDING)
                result = catalog_pilot.read_offer_page(http, url)
                issues.extend(result["issues"])
                rows.extend(row | {"product": style} for row in result["rows"])
                if not result["rows"] or len(rows) > 10000:
                    issues.append("collection_stopped")
                    break
        except (OSError, ValueError, scraper.RequestException):
            issues.append("collection_stopped")
    return rows, issues


def reconcile(rows, issues, reference):
    """Reference must be an independently authorized same-day US variant list."""
    expected = {(r["product"], r["sku"]): r for r in reference}
    if not expected or len(expected) != len(reference):
        raise ValueError("Reference missing or contains duplicate variant keys")
    got = {}
    counts = Counter(issues)
    for r in rows:
        key = (r["product"], r["sku"])
        if key in got:
            counts["duplicate_sku"] += 1
        got[key] = r
    matched = got.keys() & expected.keys()
    for key in matched:
        if Decimal(got[key]["price"]) != Decimal(expected[key]["price"]):
            counts["price_mismatch"] += 1
        if got[key]["available"] != expected[key]["available"]:
            counts["stock_mismatch"] += 1
    counts["missing_sku"] = len(expected.keys() - got.keys())
    counts["unexpected_sku"] = len(got.keys() - expected.keys())
    counts = +counts
    exact = len(matched) - counts["price_mismatch"]
    return dict(complete=False, expected=len(expected), matched=len(matched),
                variant_coverage_pct=round(100 * len(matched) / len(expected), 2),
                exact_price_pct=round(100 * exact / len(matched), 2) if matched else None,
                meets_numeric_targets=(100 * len(matched) >= 95 * len(expected)
                                       and bool(matched) and 100 * exact >= 98 * len(matched)),
                issues=dict(counts), needs_review=bool(counts))


def advice(report, *, use_ai=False):
    """Only allow internal issue codes and counts across the model boundary."""
    counts = {k: n for k, n in report["issues"].items() if k in ACTIONS and type(n) is int and n > 0}
    order = sorted(counts, key=lambda k: (-counts[k], k))
    mode = "rules"
    if order and use_ai:
        import ai
        result = ai._ask_json(json.dumps(counts), system=(
            'Prioritize retail ingestion faults by risk to pricing and inventory conclusions. '
            'Return JSON {"priority": [...]} containing all supplied keys exactly once.'),
            purpose="catalog_triage", max_tokens=350)
        priority = result.get("priority") if isinstance(result, dict) else None
        if (isinstance(priority, list) and all(isinstance(k, str) for k in priority)
                and sorted(priority) == sorted(order)):
            order, mode = priority, "model"
    return {"triage": mode, "checks": [ACTIONS[k] for k in order]}


def read(path):
    with Path(path).open("rb") as f:
        data = f.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("File exceeds 2 MB")
    return data.decode("utf-8-sig")


def export_preview(path, retailer, day, rows):
    """Exclusive creation protects previous observations. No titles, images or links."""
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["retailer","market","product_id","variant_id","date","price","currency","availability"])
    for row in rows:
        if not identifier(row["product"]) or not identifier(row["sku"]):
            raise ValueError("Unsafe product identity")
        writer.writerow([retailer, "US", row["product"], row["sku"], day.isoformat(), row["price"],
                         "USD", "in_stock" if row["available"] else "out_of_stock"])
    blob = stream.getvalue().encode()
    if len(blob) > 2_000_000:
        raise ValueError("Preview exceeds 2 MB")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
        output.write(blob)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="Private operator manifest")
    parser.add_argument("--reference", required=True)
    parser.add_argument("--supplier", help="Local feed instead of approved URL crawl")
    parser.add_argument("--output", help="New private CSV for Retailer Feeds, only on a clean report")
    parser.add_argument("--ai", action="store_true", help="Opt in to billed aggregate triage")
    args = parser.parse_args()
    config = json.loads(read(args.manifest))
    today = datetime.now(timezone.utc).date()
    if (config.get("market") != "US" or not identifier(config.get("retailer"))
            or not identifier(config.get("reference_id")) or config.get("analysis_authorized") is not True
            or date.fromisoformat(config["through"]) < today
            or (args.output and config.get("local_export_authorized") is not True)
            or (args.ai and config.get("external_triage_authorized") is not True)):
        parser.error("Check operator approval and valid US scope")
    day = date.fromisoformat(config["date"])
    if day > today or (not args.supplier and day != today):
        parser.error("Check observation date")
    reference, errors = supplier(read(args.reference))
    if errors or not reference or len({(r["product"], r["sku"]) for r in reference}) != len(reference):
        parser.error("Invalid reference data")
    if args.supplier:
        rows, issues = supplier(read(args.supplier), config.get("columns"))
    else:
        rows, issues = crawl(config["pages"])
    if not args.supplier and today != datetime.now(timezone.utc).date():
        issues.append("date_changed")
    report = reconcile(rows, issues, reference)
    if args.output and not report["needs_review"]:
        export_preview(args.output, config["retailer"], day, rows)
    print(json.dumps({"date": day.isoformat(), "retailer": config["retailer"],
                      "reference_id": config["reference_id"], **report, **advice(report, use_ai=args.ai)}))
    return 2 if report["needs_review"] else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, TypeError, ValueError, OSError, csv.Error, AttributeError):
        raise SystemExit("Batch stopped. Check grants, reference and input format.")
