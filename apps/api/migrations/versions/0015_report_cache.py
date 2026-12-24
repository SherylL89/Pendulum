"""Persist bounded, replaceable report summaries under the existing tenant policy."""
import sqlalchemy as sa
from alembic import op

revision = "0015_report_cache"
down_revision = "0014_newsletter_receipts"
branch_labels = depends_on = None


def upgrade():
    for name in ("report_counts", "assortment_report", "markdown_report"):
        op.add_column("tenants", sa.Column(name, sa.JSON(), nullable=True))


def downgrade():
    for name in ("markdown_report", "assortment_report", "report_counts"):
        op.drop_column("tenants", name)
