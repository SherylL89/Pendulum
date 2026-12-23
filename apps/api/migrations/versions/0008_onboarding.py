"""Persist company details and setup progress."""

from alembic import op
import sqlalchemy as sa

revision = "0008_onboarding"
down_revision = "0007_signals"
branch_labels = depends_on = None


def upgrade():
    op.add_column("tenants", sa.Column("company", sa.String(120), nullable=False, server_default=""))
    op.add_column("tenants", sa.Column("setup_step", sa.Integer, nullable=False, server_default="1"))


def downgrade():
    op.drop_column("tenants", "setup_step")
    op.drop_column("tenants", "company")
