"""UTC collection-day digests. No model calls or synthetic observations."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import Date, DateTime, bindparam, inspect, select, text
from sqlalchemy.orm import Session

from models import Source, Watchlist, WatchlistSource

Cadence = Literal["daily", "weekly"]


def today() -> date:
    return datetime.now(timezone.utc).date()


def watched_sources(db: Session, tenant_id: int) -> list[int]:
    return list(db.scalars(
        select(Source.id).join(WatchlistSource).join(Watchlist)
        .where(Watchlist.tenant_id == tenant_id, Watchlist.active, Source.status == "active")
        .distinct().order_by(Source.id)
    ))


# Compare like-for-like variants only. Missing or partial days cannot create drops
# or restocks. A first observation can still establish a current markdown.
DAILY = """
WITH observed AS (
    SELECT p.id AS product_id, p.title, s.canonical_url AS source, s.currency,
           p.first_seen_at, v.id AS variant_id, v.size, v.color,
           x.price, x.compare_at_price, x.available,
           y.price AS previous_price, y.available AS previous_available,
           y.compare_at_price AS previous_compare,
           row_number() OVER (PARTITION BY p.id ORDER BY v.id) AS product_row
    FROM variant_snapshots x
    JOIN source_runs r ON r.id = x.run_id AND r.complete
    JOIN variants v ON v.id = x.variant_id
    JOIN products p ON p.id = v.product_id
    JOIN sources s ON s.id = p.source_id
    LEFT JOIN source_runs last_run ON last_run.source_id = s.id
        AND last_run.observed_on = :previous AND last_run.complete
    LEFT JOIN variant_snapshots y ON y.run_id = last_run.id AND y.variant_id = v.id
    WHERE x.observed_on = :day AND s.id IN :ids
), events AS (
    SELECT 'new_products' AS kind, * FROM observed
      WHERE first_seen_at >= :start AND first_seen_at < :end AND product_row = 1
    UNION ALL SELECT 'price_drops', * FROM observed WHERE price < previous_price
    UNION ALL SELECT 'markdowns', * FROM observed WHERE price < compare_at_price
      AND (previous_compare IS NULL OR previous_compare <= previous_price
           OR price * previous_compare < previous_price * compare_at_price)
    UNION ALL SELECT 'restocks', * FROM observed WHERE available AND NOT previous_available
), ranked AS (
    SELECT *, count(*) OVER (PARTITION BY kind) AS total,
        row_number() OVER (PARTITION BY kind ORDER BY source, product_id, variant_id) AS position
    FROM events
)
SELECT kind, total, product_id, title, source, currency, variant_id, size, color,
       price, compare_at_price, previous_price FROM ranked WHERE position <= 10
ORDER BY kind, position
"""


def daily_digest(db: Session, tenant_id: int, day: date | None = None) -> dict:
    day = day or today()
    ids = watched_sources(db, tenant_id)
    start = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
    params = dict(ids=ids, day=day, previous=day - timedelta(days=1),
                  start=start, end=start + timedelta(days=1))
    coverage = db.execute(text("""
        SELECT count(*) AS complete_sources, count(y.id) AS comparable_sources
        FROM source_runs x LEFT JOIN source_runs y ON y.source_id = x.source_id
            AND y.observed_on = :previous AND y.complete
        WHERE x.observed_on = :day AND x.complete AND x.source_id IN :ids
    """).bindparams(bindparam("ids", expanding=True), bindparam("day", type_=Date),
                     bindparam("previous", type_=Date)), params).one()
    events = {}
    for kind in ("new_products", "price_drops", "markdowns", "restocks"):
        available = (coverage.comparable_sources if kind in ("price_drops", "restocks")
                     else coverage.complete_sources)
        events[kind] = {"count": 0 if available else None, "items": []}
    query = text(DAILY).bindparams(
        bindparam("ids", expanding=True), bindparam("day", type_=Date),
        bindparam("previous", type_=Date), bindparam("start", type_=DateTime(timezone=True)),
        bindparam("end", type_=DateTime(timezone=True)))
    for row in db.execute(query, params).mappings():
        item = dict(row)
        group = events[item.pop("kind")]
        group["count"] = item.pop("total")
        for key in ("price", "compare_at_price", "previous_price"):
            if item[key] is not None:
                item[key] = f"{item[key]:.2f}"
        group["items"].append(item)
    return {"cadence": "daily", "date": day.isoformat(), "watchlist": {
        "source_count": len(ids), **coverage._asdict(), **events}}


# Standalone deployments may precede the Phase 5 views. Compute the same
# observations directly from complete runs until the views are installed.
CATEGORY_FALLBACK = """
SELECT p.source_id, x.observed_on, coalesce(p.normalized_category, 'Uncategorized') AS category,
       count(DISTINCT p.id) AS product_count, avg(x.price) AS avg_price
FROM variant_snapshots x JOIN source_runs r ON r.id = x.run_id AND r.complete
JOIN variants v ON v.id = x.variant_id JOIN products p ON p.id = v.product_id
WHERE x.observed_on BETWEEN :start AND :end
GROUP BY p.source_id, x.observed_on, coalesce(p.normalized_category, 'Uncategorized')
"""

TRANSITION_FALLBACK = """
SELECT source_id, observed_on, CASE WHEN available THEN 'restock' ELSE 'sellout' END AS event_type
FROM (
    SELECT r.source_id, x.observed_on, x.available,
           lag(x.observed_on) OVER (PARTITION BY x.variant_id ORDER BY x.observed_on) AS previous_day,
           lag(x.available) OVER (PARTITION BY x.variant_id ORDER BY x.observed_on) AS previous
    FROM variant_snapshots x JOIN source_runs r ON r.id = x.run_id AND r.complete
    WHERE x.observed_on BETWEEN :baseline AND :end
) history WHERE previous <> available AND {consecutive}
"""


def market_layer(db: Session, day: date) -> dict:
    start = day - timedelta(days=6)
    params = dict(start=start.isoformat(), end=day.isoformat(),
                  baseline=(start - timedelta(days=1)).isoformat())
    schema = inspect(db.connection())
    # A migration can roll out independently of the cron image. Select only
    # contracted columns and keep working during a partial schema upgrade.
    def supports(name, fields):
        return schema.has_table(name) and fields <= {c["name"] for c in schema.get_columns(name)}

    categories = CATEGORY_FALLBACK
    if supports("daily_source_category_agg",
                {"source_id", "observed_on", "category", "product_count", "avg_price"}):
        categories = """SELECT source_id, observed_on, category, product_count, avg_price
                        FROM daily_source_category_agg"""
    consecutive = ("observed_on = previous_day + 1" if db.get_bind().dialect.name == "postgresql"
                   else "observed_on = date(previous_day, '+1 day')")
    transitions = TRANSITION_FALLBACK.format(consecutive=consecutive)
    if supports("availability_transitions", {"source_id", "observed_on", "event_type"}):
        transitions = """SELECT source_id, observed_on, event_type FROM availability_transitions
                         WHERE event_type IN ('restock', 'sellout')"""
    trends = db.execute(text(f"""
        WITH daily AS ({categories}), ranked AS (
            SELECT d.*, s.canonical_url AS source, s.currency,
                   row_number() OVER (PARTITION BY d.source_id, category ORDER BY observed_on) AS first_row,
                   row_number() OVER (PARTITION BY d.source_id, category ORDER BY observed_on DESC) AS last_row
            FROM daily d JOIN sources s ON s.id = d.source_id
            WHERE s.status = 'active' AND observed_on BETWEEN :start AND :end
        )
        SELECT source_id, source, currency, category, min(observed_on) AS first_day,
               max(observed_on) AS last_day, count(*) AS days_observed,
               max(CASE WHEN last_row = 1 THEN product_count END) AS products,
               CASE WHEN count(*) > 1 THEN
                   max(CASE WHEN last_row = 1 THEN product_count END)
                   - max(CASE WHEN first_row = 1 THEN product_count END) END AS product_change,
               max(CASE WHEN last_row = 1 THEN avg_price END) AS average_price,
               CASE WHEN count(*) > 1 THEN
                   max(CASE WHEN last_row = 1 THEN avg_price END)
                   - max(CASE WHEN first_row = 1 THEN avg_price END) END AS price_change
        FROM ranked GROUP BY source_id, source, currency, category
        ORDER BY abs(coalesce(max(CASE WHEN last_row = 1 THEN product_count END)
               - max(CASE WHEN first_row = 1 THEN product_count END), 0)) DESC, source_id, category
    """), params).mappings()
    rows = []
    for trend in trends:
        row = dict(trend)
        for key in ("first_day", "last_day"):
            row[key] = str(row[key])
        for key in ("average_price", "price_change"):
            if row[key] is not None:
                row[key] = f"{row[key]:.2f}"
        rows.append(row)
    events = db.execute(text(f"""
        WITH changes AS ({transitions})
        SELECT source_id, s.canonical_url AS source, event_type, count(*) AS events
        FROM changes JOIN sources s ON s.id = source_id
        WHERE s.status = 'active' AND observed_on BETWEEN :start AND :end
        GROUP BY source_id, s.canonical_url, event_type ORDER BY events DESC, source_id, event_type
    """), params).mappings()
    return {"categories": rows, "events": [dict(row) for row in events]}


def weekly_digest(db: Session, tenant_id: int, day: date | None = None, *, market=None) -> dict:
    day = day or today()
    if market is None:
        market = market_layer(db, day)
    ids = set(watched_sources(db, tenant_id))
    watchlist = {key: [row for row in rows if row["source_id"] in ids]
                 for key, rows in market.items()}
    return {"cadence": "weekly", "start": (day - timedelta(days=6)).isoformat(),
            "date": day.isoformat(), "market": market,
            "watchlist": {"source_count": len(ids), **watchlist}}


def generate(db: Session, tenant_id: int, cadence: Cadence) -> dict:
    return (daily_digest if cadence == "daily" else weekly_digest)(db, tenant_id)
