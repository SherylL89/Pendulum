"""Vendor candidates and collection attempt health."""
from alembic import op
import sqlalchemy as sa

revision = "0010_discovery"
down_revision = "0009_dashboard_v2"
branch_labels = depends_on = None


def upgrade():
    op.add_column("sources", sa.Column("consecutive_failures", sa.Integer(), nullable=False,
                                       server_default="0"))
    for column in ("last_success", "last_failure", "blocked_since"):
        op.add_column("sources", sa.Column(column, sa.DateTime(timezone=True)))
    # Daily runs retain the best retry, so only timestamps can be recovered.
    op.execute("""
        UPDATE sources SET
          last_success = (SELECT MAX(completed_at) FROM source_runs
                          WHERE source_id = sources.id AND status = 'success'),
          last_failure = (SELECT MAX(completed_at) FROM source_runs
                          WHERE source_id = sources.id AND status IN ('failed', 'partial'))
    """)
    op.create_table(
        "discovery_candidates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("vendor_name", sa.Text(), nullable=False),
        sa.Column("vendor_key", sa.Text(), nullable=False),
        sa.Column("discovered_from", sa.Integer(), sa.ForeignKey("sources.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending", index=True),
        sa.Column("store_url", sa.Text()),
        sa.Column("reason", sa.Text()),
        sa.UniqueConstraint("discovered_from", "vendor_key", name="uq_candidate_source_vendor"),
        sa.CheckConstraint("status IN ('pending','probed','trackable','not_found')",
                           name="ck_candidate_status"),
    )


def downgrade():
    op.drop_table("discovery_candidates")
    for column in ("last_success", "last_failure", "blocked_since", "consecutive_failures"):
        op.drop_column("sources", column)
