"""Keep tenant-scoped intake identities atomic with each saved newsletter."""
import sqlalchemy as sa
from alembic import op

revision = "0014_newsletter_receipts"
down_revision = "0013_watchlist_refresh"
branch_labels = depends_on = None


def upgrade():
    op.create_index("uq_newsletter_owner", "v1_newsletters", ["tenant_id", "id"], unique=True)
    op.create_table(
        "newsletter_receipts",
        sa.Column("tenant_id", sa.Integer, primary_key=True),
        sa.Column("receipt", sa.String(64), primary_key=True),
        sa.Column("newsletter_id", sa.Integer, nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "newsletter_id"], ["v1_newsletters.tenant_id", "v1_newsletters.id"],
                                ondelete="CASCADE"),
    )
    op.create_index("ix_newsletter_receipt_owner", "newsletter_receipts", ["tenant_id", "newsletter_id"])
    if op.get_context().dialect.name == "postgresql":
        check = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer"
        op.execute("ALTER TABLE newsletter_receipts ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON newsletter_receipts USING ({check}) WITH CHECK ({check})")


def downgrade():
    op.drop_table("newsletter_receipts")
    op.drop_index("uq_newsletter_owner", table_name="v1_newsletters")
