"""Run from apps/api. Offline synthetic weekly brief replay on disposable SQLite."""
import hashlib
import json
import os
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

START = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
DAYS = (1, 2, 7, 14, 21, 28, 35, 42, 49, 56)
PANEL = [10 * block + i for i in range(1, 5) for block in range(5)]
EXTRA = [i for i in range(1, 51) if i not in PANEL]
URLS = {i: f"https://shop{i:02}.test" for i in range(1, 51)}


def deny_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise RuntimeError("Outbound access disabled in the buyer brief sandbox")


def arm(db, plan, sources):
    import billing
    import watchlists
    from fastapi import HTTPException
    from models import Tenant, User

    t = Tenant(plan=plan)
    db.add(t)
    db.flush()
    db.info["tenant_id"] = tid = t.id
    db.add_all(User(name=f"Buyer {n}", email=f"buyer{tid}-{n}@example.test", role="admin") for n in range(2))
    db.commit()
    assert set(billing.PLANS[plan]["digests"]) == {"daily", "weekly"}
    try:
        billing.check_limit(t, "members", 10, 11)
    except HTTPException as exc:
        assert plan == "pro" and exc.status_code == 402
    else:
        assert plan == "enterprise"
    wid = watchlists.create_watchlist(watchlists.WatchlistIn(name=plan), db)["id"]

    def add(watch, sid):
        watchlists.add_source(watch, watchlists.SourceIn(url=URLS[sid]), tid, db)
    for sid in sources:
        add(wid, sid)
    other = watchlists.create_watchlist(watchlists.WatchlistIn(name="duplicate"), db)["id"]
    add(other, sources[0])
    assert billing.usage(db, tid) == {"sources": len(sources), "members": 2}
    if len(sources) == 20 and plan == "pro":
        try:
            add(wid, EXTRA[0])
        except HTTPException as exc:
            assert exc.status_code == 402
            db.rollback()
        else:
            raise AssertionError("Pro accepted source 21")
        assert billing.usage(db, tid)["sources"] == 20
    return tid


def seed(db, seed_number):
    from sqlalchemy import text
    from models import Source, SourceRun

    # Freeze the truth before seeding. Only one size drops per affected product.
    winner = EXTRA[-1 - (seed_number - 42)]
    targets = {winner: 40, PANEL[seed_number % 5]: 80, **{i: 90 for i in EXTRA[:8]}}
    ledger = {"seed": seed_number, "final_prices": targets, "first_cut_day": 55,
              "size": "S", "color": "Black", "style": 1}
    db.add_all(Source(id=i, canonical_url=url, platform="shopify", currency="USD") for i, url in URLS.items())
    db.flush()
    db.execute(text("""WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<100)
        INSERT INTO products(id, source_id, external_id, title, vendor, first_seen_at, last_seen_at)
        SELECT (s.id-1)*100+x, s.id, CAST(x AS TEXT),
            CASE x%3 WHEN 1 THEN 'Linen midi dress ' WHEN 2 THEN 'Cotton top ' ELSE 'Blue jeans ' END || x,
            'Vendor ' || (s.id%5), :start, :end FROM sources s CROSS JOIN n"""),
        {"start": START, "end": START + timedelta(days=55)})
    db.execute(text("""WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<8)
        INSERT INTO variants(id, product_id, external_id, sku, size, color, first_seen_at, last_seen_at)
        SELECT (p.id-1)*8+x, p.id, CAST(x AS TEXT), 'SKU-' || p.id || '-' || x,
             CASE x%4 WHEN 1 THEN 'S' WHEN 2 THEN 'M' WHEN 3 THEN 'L' ELSE 'XL' END,
             CASE WHEN x<=4 THEN 'Black' ELSE 'White' END, :start, :end FROM products p CROSS JOIN n"""),
        {"start": START, "end": START + timedelta(days=55)})
    for day in range(1, 57):
        at = START + timedelta(days=day-1)
        db.execute(SourceRun.__table__.insert(), [
            dict(id=day*100+i, source_id=i, observed_on=at.date(), started_at=at, completed_at=at,
                 items_found=100, status="success", complete=True) for i in URLS])
        db.execute(text("""INSERT INTO variant_snapshots(variant_id, run_id, observed_on, available, price, compare_at_price)
            SELECT v.id, :base+p.source_id, :day, true, 100, CASE WHEN :d>=55 AND v.id%8=2 THEN 150 END
            FROM variants v JOIN products p ON p.id=v.product_id"""),
            {"day": at.date(), "base": day*100, "d": day})
        if day >= 55:
            db.execute(text("UPDATE variant_snapshots SET price=:price WHERE variant_id=:v AND observed_on=:day"),
                       [{"price": price, "v": (sid-1)*800+1, "day": at.date()} for sid, price in targets.items()])
    db.commit()
    return ledger


def replay(seed_number):
    from db import SessionLocal
    import buyer_brief
    with SessionLocal() as db:
        ledger = seed(db, seed_number)
    panels = [("pro", PANEL[:5]), ("pro", PANEL), ("enterprise", PANEL), ("enterprise", PANEL + EXTRA)]
    runs = {}
    for plan, sources in panels:
        with SessionLocal() as db:
            tid = arm(db, plan, sources)
        for day in DAYS:
            with SessionLocal(tenant_id=tid) as db:
                clock = START + timedelta(days=day-1)
                start = perf_counter()
                data = buyer_brief.build(db, tid, "watched", now=clock)
                elapsed = round(1000 * (perf_counter() - start), 1)
                expected = {URLS[i]: value for i, value in ledger["final_prices"].items()
                            if i in sources and day >= ledger["first_cut_day"]}
                assert len(data["stores"]) == len(sources)
                assert data["state"] == ("review" if expected else "no_action" if day >= 8 else "insufficient_history")
                assert data["weekly_drops"] == len(expected) and not data["short_drops"]
                assert data["omitted"] == max(0, len(expected)-5)
                assert [item["source"] for item in data["items"]] == sorted(expected, key=lambda k: (expected[k], k))[:5]
                for item in data["items"]:
                    assert item["size"] == ledger["size"] and item["color"] == ledger["color"]
                    assert float(item["drop_pct"]) == 100 - expected[item["source"]]
                    assert [float(r["price"]) for r in item["path"]] == [100]*6 + [expected[item["source"]]]*2
                if plan == "enterprise" and len(sources) == 20:
                    assert data == runs[f"pro-20-{day}"]["response"]
                runs[f"{plan}-{len(sources)}-{day}"] = {"ms": elapsed, "response": data}
    return {"ledger": ledger, "requests": runs}


def main():
    sys.addaudithook(deny_network)
    os.environ.clear()
    os.environ.update(DATABASE_URL="sqlite:///:memory:", LLM_DAILY_SPEND_CAP_USD="0",
                      PENDULUM_SOURCE_MARKETS=json.dumps({url: "US" for url in URLS.values()}))
    from alembic import command
    from alembic.config import Config
    from db import engine
    import sqlalchemy
    for seed_number in (42, 43, 44):
        engine.dispose()
        config = Config("alembic.ini")
        command.upgrade(config, "head")
        result = replay(seed_number)
        result["runtime"] = [sys.version, sqlalchemy.__version__]
        result["fixture_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        print(json.dumps(result, default=str), flush=True)


if __name__ == "__main__":
    main()
