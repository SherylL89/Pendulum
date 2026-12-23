"""Trend agent: a bounded plan → gather → draft → verify → publish loop.

Each step is explicit and auditable. Max 2 verification retries; on failure the report
is published flagged unverified rather than silently dropped.
"""

import json
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import func, select

import ai
from analytics import category_trends
from catalog import Listing
from db import SessionLocal
from models import Newsletter, ProductV2, TrendReport
from signals import _watched

MAX_RETRIES = 2


def gather(db) -> dict:
    """Step 1: pull grounded aggregates the drafter is allowed to cite. They cover the
    sources the tenant watches, over the last week of complete collections."""
    listing = Listing(db, _watched(db.info["tenant_id"]))
    facts = listing.facts.c
    movers = listing.query.where(facts.price_now != facts.price_then).order_by(
        func.abs(1.0 * facts.price_now / facts.price_then - 1).desc(), ProductV2.id).limit(5)
    nl_kinds = Counter(k for (k,) in db.execute(
        select(Newsletter.kind).where(Newsletter.received_at >= datetime.utcnow() - timedelta(days=14))
    ).all())
    return {
        "week_of": str(datetime.utcnow().date()),
        "categories": category_trends(db, listing.period),
        "products_on_sale": db.scalar(select(func.count()).select_from(listing.facts)
                                      .where(facts.discount_pct > 0)),
        "largest_price_changes": [{"name": p["name"], "brand": p["brand"], "price_change_pct": p["change_pct"]}
                                  for p in listing.cards(movers)],
        "newsletter_mix_14d": dict(nl_kinds),
    }


def draft(stats: dict, feedback: str = "") -> dict | None:
    """Step 2: draft strictly from aggregates. Feedback comes from failed verification."""
    return ai._ask_json(
        "You are a fashion trend analyst. Write a weekly trend report using ONLY the aggregates below. "
        "Cite specific numbers. Do not invent any figure.\n"
        + (f"REVISION NOTE — your previous draft failed verification: {feedback}\n" if feedback else "")
        + 'JSON: {"title":str,"summary":str(1 sentence),"body":str(markdown ~350 words),'
        '"numbers_cited":[str]}\n\nAggregates:\n' + json.dumps(stats)
    )


def verify(report: dict, stats: dict) -> tuple[bool, str]:
    """Step 3: every cited number must literally exist in the gathered aggregates."""
    blob = json.dumps(stats)
    missing = [n for n in report.get("numbers_cited", []) if str(n).replace("%", "") not in blob]
    if missing:
        return False, f"numbers not found in source data: {missing}"
    return True, ""


def run_trend_agent() -> dict:
    db = SessionLocal()
    try:
        stats = gather(db)
        report, verified, note = None, False, ""
        for attempt in range(MAX_RETRIES + 1):
            report = draft(stats, feedback=note)
            if report is None:  # no API key → deterministic fallback
                report = ai.generate_trend_report(stats)
                verified = True
                break
            verified, note = verify(report, stats)
            if verified:
                break
        t = TrendReport(
            title=report["title"], kind="industry", season="Generated",
            summary=report["summary"] + ("" if verified else " [unverified]"),
            body=report["body"],
        )
        db.add(t)
        db.commit()
        return {"id": t.id, "title": t.title, "verified": verified, "attempts": attempt + 1}
    finally:
        db.close()
