"""v2 market-data schema

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("canonical_url", sa.Text, nullable=False),
        sa.Column("platform", sa.Text, nullable=False),
        sa.Column("currency", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("robots_txt_checked_at", TS),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("canonical_url", name="uq_sources_canonical_url"),
    )
    op.create_table(
        "brands",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("discovered_from_vendor", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("name", name="uq_brands_name"),
    )
    op.create_table(
        "products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("external_id", sa.Text, nullable=False),
        sa.Column("handle", sa.Text),
        sa.Column("vendor", sa.Text),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("brand_id", sa.Integer, sa.ForeignKey("brands.id")),
        sa.Column("published_at", TS),
        sa.Column("created_at_source", TS),
        sa.Column("first_seen_at", TS, nullable=False),
        sa.Column("last_seen_at", TS, nullable=False),
        sa.Column("image_url", sa.Text),
        sa.Column("raw_category", sa.Text),
        sa.Column("normalized_category", sa.Text),
        sa.Column("normalized_subcategory", sa.Text),
        sa.Column("normalized_material", sa.Text),
        sa.Column("normalized_color", sa.Text),
        sa.Column("normalized_print", sa.Text),
        sa.Column("enriched", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("enrichment_source", sa.Text),
        sa.Column("enrichment_model", sa.Text),
        sa.Column("enrichment_version", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_products_source_id_external_id"),
    )
    op.create_index("ix_products_brand_id", "products", ["brand_id"])
    op.create_table(
        "variants",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("external_id", sa.Text, nullable=False),
        sa.Column("size", sa.Text),
        sa.Column("color", sa.Text),
        sa.Column("sku", sa.Text),
        sa.Column("first_seen_at", TS, nullable=False),
        sa.Column("last_seen_at", TS, nullable=False),
        sa.UniqueConstraint("product_id", "external_id", name="uq_variants_product_id_external_id"),
    )
    op.create_table(
        "source_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("observed_on", sa.Date, nullable=False),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("completed_at", TS),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("pages_fetched", sa.Integer, nullable=False, server_default="0"),
        sa.Column("items_found", sa.Integer, nullable=False, server_default="0"),
        sa.Column("items_upserted", sa.Integer, nullable=False, server_default="0"),
        sa.Column("complete", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("error_message", sa.Text),
        sa.UniqueConstraint("source_id", "observed_on", name="uq_source_runs_source_id_observed_on"),
        sa.CheckConstraint("status <> 'success' OR items_found > 0", name="ck_source_runs_success_has_items"),
        sa.CheckConstraint("NOT complete OR status = 'success'", name="ck_source_runs_complete_is_success"),
    )
    op.create_table(
        "variant_snapshots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("variant_id", sa.Integer, sa.ForeignKey("variants.id"), nullable=False),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("source_runs.id"), nullable=False),
        sa.Column("observed_on", sa.Date, nullable=False),
        sa.Column("available", sa.Boolean, nullable=False),
        sa.Column("price", sa.Numeric(10, 2), nullable=False),
        sa.Column("compare_at_price", sa.Numeric(10, 2)),
        sa.Column("feed_position", sa.Integer),
        sa.UniqueConstraint("variant_id", "observed_on", name="uq_variant_snapshots_variant_id_observed_on"),
    )
    op.create_table(
        "raw_feed_archive",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), nullable=False),
        sa.Column("observed_on", sa.Date, nullable=False),
        sa.Column("response_body", sa.LargeBinary, nullable=False),
        sa.Column("pages", sa.Integer),
        sa.Column("bytes_raw", sa.Integer),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    for table in ("raw_feed_archive", "variant_snapshots", "source_runs", "variants",
                  "products", "brands", "sources"):
        op.drop_table(table)
