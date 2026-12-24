"""Keep the latest manual refresh status with its tenant."""
from alembic import op
import sqlalchemy as sa

revision = "0013_watchlist_refresh"
down_revision = "0012_merge_wave2"
branch_labels = depends_on = None


def upgrade():
    op.add_column("tenants", sa.Column("watchlist_refresh", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("tenants", "watchlist_refresh")
