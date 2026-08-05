"""Lightweight additive migrations.

SQLAlchemy's create_all() creates missing *tables* but never adds columns to
existing ones — so a schema change would silently break a live database.
This adds any missing columns on startup. Additive only: it never drops or
alters existing data. Portable across SQLite and Postgres.

(For destructive or type-changing migrations, graduate to Alembic.)
"""

from sqlalchemy import inspect, text

from db import engine

# table -> {column: DDL type}
WANTED: dict[str, dict[str, str]] = {
    "products": {
        "image_url": "VARCHAR(500)",
        "feedback_cache": "TEXT",
        "feedback_hash": "VARCHAR(64)",
        "subcategory": "VARCHAR(120)",
        "material": "VARCHAR(120)",
        "compare_at_price": "FLOAT",
        "discount_pct": "FLOAT",
        "total_variants": "INTEGER",
        "available_variants": "INTEGER",
        "sold_out_ratio": "FLOAT",
        "feed_position": "INTEGER",
        "style": "VARCHAR(120)",
        "print_pattern": "VARCHAR(120)",
        "color_family": "VARCHAR(40)",
        "enriched": "INTEGER",
        "demand_score": "FLOAT",
    },
    "price_points": {
        "sold_out_ratio": "FLOAT",
    },
    "newsletters": {
        "read": "INTEGER",
    },
}

DEFAULTS = {"FLOAT": "0", "INTEGER": "0"}


def run() -> list[str]:
    """Add missing columns. Returns a list of applied changes.

    Uses a single pooled connection (one transaction per statement, so a failed
    ALTER on Postgres can't poison the rest) rather than a connection per column.
    """
    applied: list[str] = []
    insp = inspect(engine)
    tables = set(insp.get_table_names())

    todo: list[tuple[str, str, str]] = []
    for table, columns in WANTED.items():
        if table not in tables:
            continue  # create_all builds it with the full schema
        existing = {c["name"] for c in insp.get_columns(table)}
        todo += [(table, name, ddl) for name, ddl in columns.items() if name not in existing]

    if not todo:
        return []

    with engine.connect() as conn:
        for table, name, ddl in todo:
            default = DEFAULTS.get(ddl)
            stmt = f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"
            if default:
                stmt += f" DEFAULT {default}"
            try:
                with conn.begin():
                    conn.execute(text(stmt))
                applied.append(f"{table}.{name}")
            except Exception as e:  # pragma: no cover - defensive
                print(f"WARNING: migration failed for {table}.{name}: {e}")

    if applied:
        print(f"Migrations applied: {', '.join(applied)}")
    return applied


if __name__ == "__main__":
    run()
