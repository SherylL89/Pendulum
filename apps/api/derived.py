"""The derived views (defined in migration 0006_signals): columns, and refreshing them.

Each row is an observed availability change, or demand inferred from one. The feeds show
whether a variant is available, never how many units exist or were bought."""

from sqlalchemy import Date, Integer, Numeric, Text, column, table, text

from db import SessionLocal

transitions = table(
    "availability_transitions",
    column("source_id", Integer), column("product_id", Integer), column("variant_id", Integer),
    column("event_type", Text),      # restock | sellout | possible_delisting | delisting
    column("previous_on", Date), column("observed_on", Date), column("uncertainty_days", Integer),
    column("confirmed_on", Date), column("sold_out_on", Date),
    column("price", Numeric(10, 2)), column("compare_at_price", Numeric(10, 2)), column("marked_down", Integer),
)

demand_signals = table(
    "demand_signals",
    column("source_id", Integer), column("product_id", Integer),
    column("observed_on", Date), column("window_start", Date),
    column("signal_type", Text),     # demand | sellout | restock
    column("confidence", Text),      # high | medium | low
    column("sizes_changed", Integer), column("marked_down", Integer),
)


def refresh() -> bool:
    """Recompute after snapshots or categories change. Never raises: the collected data is
    already committed, and the views keep serving their previous contents."""
    try:
        with SessionLocal() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SELECT refresh_derived_views()"))
                db.commit()
        return True
    except Exception as e:
        print(f"ERROR: derived views were not refreshed: {type(e).__name__}: {e}")
        return False
