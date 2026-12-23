"""Store each tenant's plan and Stripe customer."""

from alembic import op
import sqlalchemy as sa

revision = "0010_billing"
down_revision = "0009_dashboard_v2"
branch_labels = depends_on = None


def upgrade():
    op.add_column("tenants", sa.Column("plan", sa.String(20), nullable=False, server_default="free"))
    op.add_column("tenants", sa.Column("stripe_customer_id", sa.String(255)))
    op.create_index("ix_tenants_stripe_customer_id", "tenants", ["stripe_customer_id"], unique=True)


def downgrade():
    op.drop_index("ix_tenants_stripe_customer_id", "tenants")
    op.drop_column("tenants", "stripe_customer_id")
    op.drop_column("tenants", "plan")
