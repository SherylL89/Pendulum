"""Derived views and /signals: real schema, hand-written observations.

Run as described in test_scraper.py; set TEST_DATABASE_URL to cover the materialized views."""

import os
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from test_scraper import Store, clean, product, run, schema  # noqa: F401  (fixtures)

os.environ.setdefault("JWT_SECRET", "s" * 32)

import derived
from db import SessionLocal, engine
from models import ProductV2, Source, SourceRun, Tenant, Variant, VariantSnapshot, Watchlist, WatchlistSource

DAY1 = date(2026, 12, 1)


def day(n):
    return DAY1 + timedelta(days=n - 1)


def at(n):
    return datetime(2026, 12, 1, 6, tzinfo=timezone.utc) + timedelta(days=n - 1)


@pytest.fixture(autouse=True)
def no_watchlists():
    yield
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM watchlist_sources"))
        conn.execute(text("DELETE FROM watchlists"))


def observe(variants, partial=(), missing_runs=(), url="https://shop.test", title="Slip Dress",
            vendor="Real Brand", category="Dresses"):
    """variants: {size or (size, color): "1100-1"}, one character per day: 1 in stock, 0 sold out,
    - absent from the feed. "0@80" style values are given as lists: ["1", "0@80", "1@80/100"]."""
    with SessionLocal() as db:
        source = db.query(Source).filter_by(canonical_url=url).one_or_none()
        if source is None:
            source = Source(canonical_url=url, platform="shopify", currency="USD")
            db.add(source)
            db.flush()
        p = ProductV2(source_id=source.id, external_id=title, title=title, vendor=vendor,
                      normalized_category=category, first_seen_at=at(1), last_seen_at=at(1))
        db.add(p)
        db.flush()
        runs = {r.observed_on: r for r in db.query(SourceRun).filter_by(source_id=source.id)}
        for i in range(1, max(map(len, variants.values())) + 1):
            if i not in missing_runs and day(i) not in runs:
                complete = i not in partial
                runs[day(i)] = r = SourceRun(
                    source_id=source.id, observed_on=day(i), started_at=at(i), items_found=1,
                    completed_at=datetime.now(timezone.utc),
                    status="success" if complete else "partial", complete=complete)
                db.add(r)
        db.flush()
        for key, states in variants.items():
            size, color = key if isinstance(key, tuple) else (key, None)
            v = Variant(product_id=p.id, external_id=str(key), size=size, color=color,
                        first_seen_at=at(1), last_seen_at=at(1))
            db.add(v)
            db.flush()
            for i, state in enumerate(states, start=1):
                if state == "-" or day(i) not in runs:
                    continue
                available, _, prices = state.partition("@")
                price, _, compare = prices.partition("/")
                db.add(VariantSnapshot(variant_id=v.id, run_id=runs[day(i)].id, observed_on=day(i),
                                       available=available == "1", price=price or 100,
                                       compare_at_price=compare or None))
        db.commit()
        ids = p.id, source.id
    assert derived.refresh()
    return ids


def transitions():
    with SessionLocal() as db:
        return [(r.event_type, r.previous_on, r.observed_on, r.uncertainty_days)
                for r in db.execute(derived.transitions.select().order_by(
                    derived.transitions.c.observed_on, derived.transitions.c.variant_id))]


def demand():
    with SessionLocal() as db:
        return [(r.signal_type, r.confidence, r.observed_on)
                for r in db.execute(derived.demand_signals.select().order_by(
                    derived.demand_signals.c.observed_on, derived.demand_signals.c.signal_type))]


# ───────────────────────── availability_transitions ─────────────────────────

def test_restock_and_sellout_between_consecutive_days():
    observe({"S": "11001"})
    assert transitions() == [("sellout", day(2), day(3), 0), ("restock", day(4), day(5), 0)]


def test_first_observation_is_a_baseline():
    observe({"S": "000", "M": "-11"})
    assert transitions() == []


@pytest.mark.parametrize("gap", [{"partial": (2, 3)}, {"missing_runs": (2, 3)}])
def test_incomplete_runs_widen_the_interval(gap):
    observe({"S": "1010"}, **gap)
    assert transitions() == [("sellout", day(1), day(4), 2)]


def test_absence_needs_a_second_complete_run_to_be_a_delisting():
    observe({"M": "111", "S": "11-"})
    assert transitions() == [("possible_delisting", day(2), day(3), 0)]
    with SessionLocal() as db:
        r = db.execute(derived.transitions.select()).one()
        assert r.confirmed_on is None


def test_confirmed_delisting_and_partial_runs_do_not_confirm():
    observe({"M": "11111", "S": "11---"}, partial=(4,))
    with SessionLocal() as db:
        r, = db.execute(derived.transitions.select()).all()
    assert (r.event_type, r.previous_on, r.observed_on, r.confirmed_on) == ("delisting", day(2), day(3), day(5))


def test_return_after_absence_is_not_an_event():
    observe({"M": "1111", "S": "0-11", "L": "1-00"})
    assert transitions() == []


def test_sources_do_not_share_run_history():
    observe({"S": "1111"})
    observe({"S": "10"}, url="https://other.test")
    assert transitions() == [("sellout", day(1), day(2), 0)]


# ───────────────────────── demand_signals ─────────────────────────

def test_broad_sellout_then_multi_size_restock_at_full_price_is_high():
    observe({"S": "100011", "M": "110001", "L": "111111"})
    assert demand() == [
        ("sellout", "low", day(2)), ("sellout", "medium", day(3)),
        ("restock", "low", day(5)), ("demand", "high", day(6))]


@pytest.mark.parametrize("states", [
    ["1", "0", "1@80/100"],                 # restocked below list price
    ["1", "0", "1@80"],                     # price cut without a compare-at price
    ["1@80/100", "0@100", "1@100"],         # sold out on markdown, restocked at full price
])
def test_markdown_lowers_demand(states):
    observe({"S": states, "M": ["1", "0", "1"]})
    assert demand()[-1] == ("demand", "low", day(3))


def test_multi_size_sellout_with_markdown_is_low():
    observe({"S": ["1@80/100", "0@80/100"], "M": "10"})
    assert demand() == [("sellout", "low", day(2))]


def test_colours_of_one_size_are_not_a_broad_sellout():
    observe({("S", "Red"): "101", ("S", "Blue"): "101", (None, "Green"): "101", (None, "Pink"): "101"})
    assert demand() == [("sellout", "low", day(2)), ("restock", "low", day(3))]


def test_restock_of_sizes_already_out_at_baseline_is_not_demand():
    observe({"S": "01", "M": "01"})
    assert demand() == [("restock", "low", day(2))]


def test_sellouts_more_than_two_weeks_apart_are_not_broad():
    observe({"S": "1" + "0" * 19, "M": "1" * 16 + "0" * 4})
    assert demand() == [("sellout", "low", day(2)), ("sellout", "low", day(17))]


# ───────────────────────── daily_source_category_agg ─────────────────────────

def test_daily_aggregates():
    observe({"S": ["1@80/100"] * 4, "M": ["1@120"] * 4}, title="A")
    observe({"S": ["1@50"] * 1}, title="B")
    observe({"S": ["-", "1@30", "1@30", "1@30"]}, title="C", category=None)
    with SessionLocal() as db:
        rows = db.execute(text("""SELECT observed_on, category, product_count, avg_price, markdown_pct,
            new_products, delisted_products FROM daily_source_category_agg ORDER BY 1, 2""")).all()
    got = [(int(str(r[0])[-2:]), r[1], r[2], *(None if x is None else float(x) for x in r[3:])) for r in rows]
    assert got == [
        (1, "Dresses", 2, 75, 50, None, None),
        (2, "Dresses", 1, 100, 100, 0, None),
        (2, "Uncategorized", 1, 30, 0, 1, None),
        (3, "Dresses", 1, 100, 100, 0, 1),
        (3, "Uncategorized", 1, 30, 0, 0, 0),
        (4, "Dresses", 1, 100, 100, 0, 0),
        (4, "Uncategorized", 1, 30, 0, 0, 0),
    ]


def test_collection_refreshes_the_views(run):
    def store(available):
        p = product(1)
        p["variants"][0]["available"] = available
        return Store([p])
    assert run(store(True), at=at(1))["derived_refreshed"]
    run(store(False), at=at(2))
    assert transitions() == [("sellout", day(1), day(2), 0)]


# ───────────────────────── API ─────────────────────────

@pytest.fixture
def clients():
    from main import app
    out = []
    for name in ("sig-a", "sig-b"):
        client = TestClient(app)
        body = {"email": f"{name}@example.com", "password": "very long password"}
        client.post("/auth/register", json=body)  # 409 on later tests: the account is kept
        client.headers["Authorization"] = client.post("/auth/login", json=body).headers["Authorization"]
        client.tenant_id = client.get("/auth/me").json()["tenant_id"]
        out.append(client)
    return out


def watch(client, *source_ids, active=True):
    with SessionLocal(tenant_id=client.tenant_id) as db:
        w = Watchlist(tenant_id=client.tenant_id, active=active)
        db.add(w)
        db.flush()
        db.add_all(WatchlistSource(watchlist_id=w.id, source_id=s) for s in source_ids)
        db.commit()


def test_requires_a_session():
    from main import app
    assert TestClient(app).get("/signals").status_code == 401
    assert TestClient(app).get("/signals/1").status_code == 401


def test_only_watched_sources_are_visible(clients):
    a, b = clients
    pa, sa = observe({"S": "10"}, title="A")
    pb, sb = observe({"S": "10"}, title="B", vendor="Other Brand", url="https://other.test")
    watch(a, sa)
    watch(a, sb, active=False)
    watch(b, sa, sb)
    assert [i["product_id"] for i in a.get("/signals").json()["items"]] == [pa]
    assert a.get("/signals").json()["brands"] == ["Real Brand"]
    assert {i["product_id"] for i in b.get("/signals").json()["items"]} == {pa, pb}
    assert a.get(f"/signals/{pb}").status_code == 404
    assert b.get(f"/signals/{pb}").status_code == 200


def test_signals_carry_their_evidence(clients):
    a, _ = clients
    pid, sid = observe({"S": "1001", "M": "1101", "L": "1111"}, partial=())
    watch(a, sid)
    body = a.get("/signals").json()
    assert body["tracking"] == {"sources": 1, "complete_days": 4}
    assert (body["total"], body["brands"], body["categories"]) == (2, ["Real Brand"], ["Dresses"])
    top, sellout = body["items"]
    assert (top["signal_type"], top["confidence"], top["observed_on"]) == ("demand", "high", "2026-12-04")
    assert [(e["event"], e["size"], e["observed_on"]) for e in top["evidence"]] == [
        ("sellout", "S", "2026-12-02"), ("sellout", "M", "2026-12-03"),
        ("restock", "S", "2026-12-04"), ("restock", "M", "2026-12-04")]
    assert top["summary"] == (
        "2 sizes (S, M) observed sold out between 2026-12-02 and 2026-12-03; "
        "2 sizes (S, M) observed back in stock on 2026-12-04; no markdown observed")
    assert (sellout["signal_type"], sellout["confidence"]) == ("sellout", "medium")

    detail = a.get(f"/signals/{pid}").json()
    assert [s["observed_on"] for s in detail["signals"]] == ["2026-12-04", "2026-12-03", "2026-12-02"]
    assert len(detail["changes"]) == 4 and detail["changes"][0]["event"] == "restock"
    assert "sales" not in str(body).lower() + str(detail).lower()


def test_filters_sorting_and_paging(clients):
    a, _ = clients
    high, sid = observe({"S": "101", "M": "101"}, title="High")
    low, _ = observe({"S": "11110"}, title="Low", vendor="Other Brand", category="Tops")
    watch(a, sid)

    def ids(query=""):
        return [(i["product_id"], i["signal_type"]) for i in a.get(f"/signals{query}").json()["items"]]
    assert ids() == [(low, "sellout"), (high, "demand"), (high, "sellout")]
    assert ids("?sort=confidence") == [(high, "demand"), (high, "sellout"), (low, "sellout")]
    assert ids("?confidence=high") == ids("?signal_type=demand") == [(high, "demand")]
    assert ids("?brand=Other%20Brand") == ids("?category=Tops") == [(low, "sellout")]
    page = a.get("/signals?limit=1&offset=1").json()
    assert page["total"] == 3 and page["items"][0]["product_id"] == high
    assert a.get("/signals?confidence=certain").status_code == 422
    assert a.get("/signals?sort=name").status_code == 422
