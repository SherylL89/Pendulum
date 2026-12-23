"""Retired: Alembic (migrations/) owns the schema. Run `alembic upgrade head`.

scraper.snapshot() still calls run(), so this stays as a no-op until the Phase 2
collector rewrite. It must not alter tables: "products" is now the v2 table.
"""


def run() -> list[str]:
    return []
