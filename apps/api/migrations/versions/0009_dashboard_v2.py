"""Point collections at v2 products; index snapshots by run

v1 and v2 product IDs overlap but mean different products, so the saved v1 IDs move aside
instead of being reinterpreted.

Revision ID: 0009_dashboard_v2
Revises: 0008_onboarding
"""

from alembic import op
import sqlalchemy as sa

revision = "0009_dashboard_v2"
down_revision = "0008_onboarding"
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE collections RENAME COLUMN product_ids TO v1_product_ids")
    with op.batch_alter_table("collections") as batch:
        batch.alter_column("v1_product_ids", existing_type=sa.JSON(), nullable=True)
        batch.add_column(sa.Column("product_ids", sa.JSON(), nullable=False, server_default="[]"))
    op.create_index("ix_variant_snapshots_run_id", "variant_snapshots", ["run_id"])


def downgrade():
    op.drop_index("ix_variant_snapshots_run_id", "variant_snapshots")
    op.execute("UPDATE collections SET v1_product_ids = '[]' WHERE v1_product_ids IS NULL")
    with op.batch_alter_table("collections") as batch:
        batch.drop_column("product_ids")
        batch.alter_column("v1_product_ids", existing_type=sa.JSON(), nullable=False)
    op.execute("ALTER TABLE collections RENAME COLUMN v1_product_ids TO product_ids")
