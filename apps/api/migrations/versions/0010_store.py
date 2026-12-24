"""Private Shopify installation and order lines."""

import sqlalchemy as sa
from alembic import op

revision = "0010_store"
down_revision = "0009_dashboard_v2"
branch_labels = depends_on = None


def upgrade():
    def identity():
        return (sa.Column("id", sa.Integer, primary_key=True),
                sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False))

    op.create_table(
        "connected_stores", *identity(),
        sa.Column("shop_domain", sa.Text, nullable=False),
        sa.Column("access_token_encrypted", sa.LargeBinary, nullable=False),
        sa.Column("scopes", sa.Text, nullable=False),
        sa.Column("installed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True)),
        sa.Column("calibration", sa.JSON),
        sa.UniqueConstraint("tenant_id"),
    )
    op.create_table(
        "own_sales", *identity(),
        sa.Column("line_item_id", sa.Text, nullable=False),
        sa.Column("product_external_id", sa.Text, nullable=False),
        sa.Column("variant_external_id", sa.Text, nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("revenue", sa.Numeric(18, 4), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "line_item_id"),
    )
    for table in ("connected_stores", "own_sales"):
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
        if op.get_context().dialect.name == "postgresql":
            check = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer"
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            op.execute(f"CREATE POLICY tenant_scope ON {table} USING ({check}) WITH CHECK ({check})")


def downgrade():
    op.drop_table("own_sales")
    op.drop_table("connected_stores")
