"""v1 baseline: bring any database to the full v1 schema

Works on an empty database and on one built by the old create_all() + migrate.run()
startup code: missing tables are created, missing columns are added, and nothing
that already exists is altered.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

metadata = sa.MetaData()


def _col(name, type_, *args):
    return sa.Column(name, type_, *args, nullable=False)


sa.Table(
    "users", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("name", sa.String(120)),
    sa.Column("email", sa.String(255), nullable=False, unique=True),
    _col("role", sa.String(20)),
)
sa.Table(
    "preferences", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("user_id", sa.Integer, sa.ForeignKey("users.id")),
    _col("categories", sa.JSON),
    _col("competitors", sa.JSON),
    _col("inspirations", sa.JSON),
    _col("price_tier", sa.String(30)),
)
sa.Table(
    "products", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("name", sa.String(255)),
    _col("brand", sa.String(120)),
    _col("retailer", sa.String(120)),
    _col("category", sa.String(120)),
    _col("price", sa.Float),
    _col("currency", sa.String(8)),
    _col("change_pct", sa.Float),
    _col("sales_rank", sa.Integer),
    _col("review_rank", sa.Integer),
    _col("launch_date", sa.String(20)),
    _col("attrs", sa.JSON),
    _col("image_hue", sa.Integer),
    _col("image_url", sa.String(500)),
    _col("feedback_cache", sa.JSON),
    _col("feedback_hash", sa.String(64)),
    _col("subcategory", sa.String(120)),
    _col("material", sa.String(120)),
    _col("compare_at_price", sa.Float),
    _col("discount_pct", sa.Float),
    _col("total_variants", sa.Integer),
    _col("available_variants", sa.Integer),
    _col("sold_out_ratio", sa.Float),
    _col("feed_position", sa.Integer),
    _col("style", sa.String(120)),
    _col("print_pattern", sa.String(120)),
    _col("color_family", sa.String(40)),
    _col("enriched", sa.Integer),
    _col("demand_score", sa.Float),
)
sa.Table(
    "price_points", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("product_id", sa.Integer, sa.ForeignKey("products.id")),
    _col("date", sa.String(20)),
    _col("brand_price", sa.Float),
    _col("retailer_price", sa.Float),
    _col("promo", sa.String(255)),
    _col("sold_out_ratio", sa.Float),
)
sa.Table(
    "reviews", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("product_id", sa.Integer, sa.ForeignKey("products.id")),
    _col("text", sa.Text),
    _col("rating", sa.Integer),
)
sa.Table(
    "collections", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("name", sa.String(120)),
    _col("owner_id", sa.Integer, sa.ForeignKey("users.id")),
    _col("product_ids", sa.JSON),
    _col("shared_with", sa.JSON),
)
sa.Table(
    "newsletters", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("brand", sa.String(120)),
    _col("subject", sa.String(255)),
    _col("kind", sa.String(50)),
    _col("received_at", sa.DateTime),
    _col("body", sa.Text),
    _col("read", sa.Integer),
)
sa.Table(
    "scrape_runs", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("ran_at", sa.DateTime),
    _col("mode", sa.String(20)),
    _col("items", sa.Integer),
)
sa.Table(
    "trend_reports", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    _col("title", sa.String(255)),
    _col("kind", sa.String(30)),
    _col("season", sa.String(50)),
    _col("summary", sa.Text),
    _col("body", sa.Text),
    _col("created_at", sa.DateTime),
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())
    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            table.create(bind)
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name not in existing:
                # Same rule as the old migrate.py: nullable, numbers default to 0.
                numeric = isinstance(col.type, (sa.Integer, sa.Float))
                op.add_column(table.name, sa.Column(
                    col.name, col.type, nullable=True, server_default="0" if numeric else None))


def downgrade() -> None:
    """Deliberately a no-op: these tables may predate Alembic and hold real data."""
