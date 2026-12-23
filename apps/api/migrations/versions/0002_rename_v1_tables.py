"""rename products and newsletters to v1_* so v2 can use the names

Foreign keys from price_points and reviews follow the rename automatically.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _rename(old: str, new: str) -> None:
    op.rename_table(old, new)
    # Postgres keeps the old index and sequence names, which would then sit on the
    # names the v2 tables want.
    if op.get_context().dialect.name == "postgresql":
        op.execute(f"ALTER INDEX IF EXISTS {old}_pkey RENAME TO {new}_pkey")
        op.execute(f"ALTER SEQUENCE IF EXISTS {old}_id_seq RENAME TO {new}_id_seq")


def upgrade() -> None:
    _rename("products", "v1_products")
    _rename("newsletters", "v1_newsletters")


def downgrade() -> None:
    _rename("v1_newsletters", "newsletters")
    _rename("v1_products", "products")
