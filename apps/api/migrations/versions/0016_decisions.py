"""Append-only merchandising events, ordered independently per team and mode."""
import sqlalchemy as sa
from alembic import op

revision = "0016_decisions"
down_revision = "0015_report_cache"
branch_labels = depends_on = None


def upgrade():
    op.create_table("planning_events",
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("mode", sa.String(8), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False))
    if op.get_context().dialect.name == "postgresql":
        check = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer"
        op.execute("ALTER TABLE planning_events ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON planning_events USING ({check}) WITH CHECK ({check})")


def downgrade():
    op.drop_table("planning_events")
