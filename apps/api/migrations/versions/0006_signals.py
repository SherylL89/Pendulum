"""Watchlists and the derived layer: availability transitions, demand signals, daily aggregates

Snapshots are the only stored facts. Everything here can be dropped and recomputed.
PostgreSQL uses materialized views, refreshed by refresh_derived_views() after each
collection. SQLite (dev) has none, so it uses plain views over the same SQL.

Revision ID: 0006_signals
Revises: 0005_merge
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_signals"
down_revision = "0005_merge"
branch_labels = None
depends_on = None

# One row per observed change of one variant between two CONSECUTIVE COMPLETE runs of its
# source. Partial and failed runs are ignored; they only widen the interval in which the
# change happened: after previous_on, up to and including observed_on. uncertainty_days
# counts the days in between without a complete run (0 = consecutive days).
#
# A variant missing from a complete run is a possible_delisting, and a delisting once the
# next complete run misses it too. If it is back by then, nothing is reported. A variant
# that returns after an absence starts from an unknown state, so its first observation is
# never a restock or sellout.
#
# marked_down: below the list price, or below the variant's own highest price in its last
# 14 observations. For a sellout, at either end of the interval.
TRANSITIONS = """
WITH runs AS (
    SELECT id, source_id, observed_on,
           ROW_NUMBER() OVER w AS seq,
           LEAD(observed_on) OVER w AS next_on,
           LEAD(observed_on, 2) OVER w AS second_next_on
    FROM source_runs
    WHERE complete
    WINDOW w AS (PARTITION BY source_id ORDER BY observed_on)
), observed AS (
    SELECT r.source_id, r.seq, r.observed_on, r.next_on, r.second_next_on,
           v.product_id, s.variant_id, s.available, s.price, s.compare_at_price,
           CASE WHEN s.compare_at_price > s.price
                  OR s.price < MAX(s.price) OVER (PARTITION BY s.variant_id ORDER BY r.observed_on
                                                  ROWS BETWEEN 13 PRECEDING AND CURRENT ROW)
                THEN 1 ELSE 0 END AS marked_down
    FROM variant_snapshots s
    JOIN runs r ON r.id = s.run_id
    JOIN variants v ON v.id = s.variant_id
), neighbours AS (
    SELECT observed.*,
           LAG(seq) OVER w AS previous_seq,
           LAG(observed_on) OVER w AS previous_on,
           LAG(available) OVER w AS previous_available,
           LAG(marked_down) OVER w AS previously_marked_down,
           LEAD(seq) OVER w AS next_seq
    FROM observed
    WINDOW w AS (PARTITION BY variant_id ORDER BY observed_on)
), flips AS (
    SELECT source_id, product_id, variant_id,
           CASE WHEN available THEN 'restock' ELSE 'sellout' END AS event_type,
           previous_on, observed_on, price, compare_at_price,
           CASE WHEN marked_down = 1 OR (NOT available AND previously_marked_down = 1)
                THEN 1 ELSE 0 END AS marked_down
    FROM neighbours
    WHERE previous_seq = seq - 1 AND available <> previous_available
), changes AS (
    SELECT source_id, product_id, variant_id, event_type, previous_on, observed_on,
           CAST(NULL AS DATE) AS confirmed_on,
           CASE WHEN event_type = 'restock' AND LAG(event_type) OVER w = 'sellout'
                THEN LAG(observed_on) OVER w END AS sold_out_on,
           price, compare_at_price, marked_down
    FROM flips
    WINDOW w AS (PARTITION BY variant_id ORDER BY observed_on)
    UNION ALL
    SELECT source_id, product_id, variant_id,
           CASE WHEN second_next_on IS NULL THEN 'possible_delisting' ELSE 'delisting' END,
           observed_on, next_on, second_next_on, NULL, price, compare_at_price, marked_down
    FROM neighbours
    WHERE next_on IS NOT NULL AND (next_seq IS NULL OR next_seq > seq + 2)
)
SELECT changes.*, {days_between} - 1 AS uncertainty_days FROM changes
"""

# One row per product and day with a sellout or restock. Each looks back 14 days, because
# the sizes of a product rarely sell out on the same day. "Broad" means at least two
# distinct sizes; colours of one size, and variants without a size, do not count.
#   demand   broad sellout, then at least two of those sizes restocked
#            → high at full price, low if any of it involved a markdown
#   sellout  → medium for at least two sizes without markdown, else low
#   restock  any other restock, including sizes already out when tracking began → low
DEMAND_SIGNALS = """
WITH events AS (
    SELECT t.source_id, t.product_id, t.variant_id, v.size, t.event_type, t.observed_on,
           t.sold_out_on, t.price, t.marked_down
    FROM availability_transitions t
    JOIN variants v ON v.id = t.variant_id
    WHERE t.event_type IN ('sellout', 'restock')
), broad_sellouts AS (
    SELECT DISTINCT a.variant_id, a.observed_on
    FROM events a
    JOIN events b ON b.product_id = a.product_id AND b.size <> a.size
    WHERE a.event_type = 'sellout' AND b.event_type = 'sellout'
      AND b.observed_on BETWEEN {a_minus_13} AND {a_plus_13}
), linked AS (
    SELECT e.product_id, e.size, e.event_type, e.observed_on,
           CASE WHEN b.variant_id IS NOT NULL THEN e.size END AS cycled_size,
           CASE WHEN e.marked_down = 1 OR s.marked_down = 1 OR e.price < s.price
                THEN 1 ELSE 0 END AS marked_down
    FROM events e
    LEFT JOIN events s ON s.variant_id = e.variant_id AND s.event_type = 'sellout'
                      AND s.observed_on = e.sold_out_on
    LEFT JOIN broad_sellouts b ON b.variant_id = e.variant_id AND b.observed_on = e.sold_out_on
), anchors AS (
    SELECT DISTINCT source_id, product_id, event_type, observed_on, {observed_minus_13} AS window_start
    FROM events
), scored AS (
    SELECT a.source_id, a.product_id, a.event_type, a.observed_on, a.window_start,
           COUNT(DISTINCT l.size) AS sizes_changed,
           COUNT(DISTINCT l.cycled_size) AS sizes_cycled,
           MAX(l.marked_down) AS marked_down
    FROM anchors a
    JOIN linked l ON l.product_id = a.product_id AND l.event_type = a.event_type
                 AND l.observed_on BETWEEN a.window_start AND a.observed_on
    GROUP BY a.source_id, a.product_id, a.event_type, a.observed_on, a.window_start
)
SELECT source_id, product_id, observed_on, window_start,
       CASE WHEN event_type = 'sellout' THEN 'sellout'
            WHEN sizes_cycled >= 2 THEN 'demand' ELSE 'restock' END AS signal_type,
       CASE WHEN marked_down = 1 THEN 'low'
            WHEN event_type = 'restock' AND sizes_cycled >= 2 THEN 'high'
            WHEN event_type = 'sellout' AND sizes_changed >= 2 THEN 'medium'
            ELSE 'low' END AS confidence,
       sizes_changed, marked_down
FROM scored
"""

# Complete runs only. avg_price averages products, not variants, in the source's currency.
# markdown_pct is the share of products with any variant below its list price.
# new_products is NULL on a source's first complete run, when everything would be new.
# delisted_products counts on the day of confirmation (the second complete run without the
# product), so past days never change; NULL until a source has three complete runs.
DAILY_AGG = """
WITH runs AS (
    SELECT id, source_id, observed_on,
           ROW_NUMBER() OVER (PARTITION BY source_id ORDER BY observed_on) AS seq
    FROM source_runs
    WHERE complete
), present AS (
    SELECT r.source_id, r.seq, v.product_id, AVG(s.price) AS price,
           MAX(CASE WHEN s.compare_at_price > s.price THEN 1 ELSE 0 END) AS marked_down,
           LAG(r.seq) OVER (PARTITION BY v.product_id ORDER BY r.seq) AS previous_seq,
           LEAD(r.seq) OVER (PARTITION BY v.product_id ORDER BY r.seq) AS next_seq
    FROM variant_snapshots s
    JOIN runs r ON r.id = s.run_id
    JOIN variants v ON v.id = s.variant_id
    GROUP BY r.source_id, r.seq, v.product_id
), facts AS (
    SELECT source_id, seq, product_id, 1 AS present, price, marked_down,
           CASE WHEN previous_seq IS NULL THEN 1 ELSE 0 END AS is_new, 0 AS is_delisted
    FROM present
    UNION ALL
    SELECT source_id, seq + 2, product_id, 0, NULL, 0, 0, 1
    FROM present
    WHERE next_seq IS NULL OR next_seq > seq + 2
)
SELECT r.source_id, r.observed_on,
       COALESCE(p.normalized_category, 'Uncategorized') AS category,
       SUM(f.present) AS product_count,
       ROUND(AVG(f.price), 2) AS avg_price,
       ROUND(100.0 * SUM(f.marked_down) / NULLIF(SUM(f.present), 0), 1) AS markdown_pct,
       CASE WHEN r.seq > 1 THEN SUM(f.is_new) END AS new_products,
       CASE WHEN r.seq > 2 THEN SUM(f.is_delisted) END AS delisted_products
FROM facts f
JOIN runs r ON r.source_id = f.source_id AND r.seq = f.seq
JOIN products p ON p.id = f.product_id
GROUP BY r.source_id, r.observed_on, r.seq, COALESCE(p.normalized_category, 'Uncategorized')
"""

VIEWS = {  # in dependency order, with the unique key a concurrent refresh needs
    "availability_transitions": (TRANSITIONS, "variant_id, observed_on, event_type"),
    "demand_signals": (DEMAND_SIGNALS, "product_id, observed_on, signal_type"),
    "daily_source_category_agg": (DAILY_AGG, "source_id, observed_on, category"),
}


def _is_postgres() -> bool:
    return op.get_context().dialect.name == "postgresql"


def _create_watchlists() -> None:
    op.create_table(
        "watchlists",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_watchlists_tenant_id", "watchlists", ["tenant_id"])
    op.create_table(
        "watchlist_sources",
        sa.Column("watchlist_id", sa.Integer, sa.ForeignKey("watchlists.id"), primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), primary_key=True),
    )
    if _is_postgres():
        op.execute("ALTER TABLE watchlists ENABLE ROW LEVEL SECURITY")
        op.execute("""CREATE POLICY tenant_scope ON watchlists USING
            (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer)""")
        op.execute("ALTER TABLE watchlist_sources ENABLE ROW LEVEL SECURITY")
        op.execute("""CREATE POLICY tenant_scope ON watchlist_sources USING
            (EXISTS (SELECT 1 FROM watchlists WHERE id = watchlist_id))""")


def upgrade() -> None:
    # The digest branch (Phase 6) creates the same two tables; whichever runs first wins.
    if not sa.inspect(op.get_bind()).has_table("watchlists"):
        _create_watchlists()

    if _is_postgres():
        dates = {"days_between": "(observed_on - previous_on)", "observed_minus_13": "observed_on - 13",
                 "a_minus_13": "a.observed_on - 13", "a_plus_13": "a.observed_on + 13"}
    else:
        dates = {"days_between": "CAST(julianday(observed_on) - julianday(previous_on) AS INTEGER)",
                 "observed_minus_13": "date(observed_on, '-13 days')",
                 "a_minus_13": "date(a.observed_on, '-13 days')", "a_plus_13": "date(a.observed_on, '+13 days')"}
    kind = "MATERIALIZED VIEW" if _is_postgres() else "VIEW"
    for name, (query, key) in VIEWS.items():
        op.execute(f"CREATE {kind} {name} AS {query.format(**dates)}")
        if _is_postgres():
            op.execute(f"CREATE UNIQUE INDEX uq_{name} ON {name} ({key})")

    if _is_postgres():
        op.execute("CREATE INDEX ix_availability_transitions_product_id ON availability_transitions (product_id)")
        # Only an owner may refresh, but the collector and the API run as restricted roles.
        refreshes = " ".join(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {name};" for name in VIEWS)
        op.execute(f"""CREATE FUNCTION refresh_derived_views() RETURNS void
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
            AS $$ BEGIN {refreshes} END $$""")


def downgrade() -> None:
    if _is_postgres():
        op.execute("DROP FUNCTION refresh_derived_views()")
    kind = "MATERIALIZED VIEW" if _is_postgres() else "VIEW"
    for name in reversed(VIEWS):
        op.execute(f"DROP {kind} {name}")
    op.execute("DROP TABLE IF EXISTS watchlist_sources")
    op.execute("DROP TABLE IF EXISTS watchlists")
