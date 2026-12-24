"""Tenant-owned CSV sales uploads and their line items."""

from alembic import op
import sqlalchemy as sa

revision = "0010_benchmark"
down_revision = "0009_dashboard_v2"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "benchmark_uploads",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("row_count", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.UniqueConstraint("tenant_id", "id"),
    )
    op.create_table(
        "benchmark_data",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("upload_id", sa.Integer, nullable=False),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("sku", sa.String(120), nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("revenue", sa.Numeric(14, 2), nullable=False),
        sa.Column("date", sa.Date, nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "upload_id"],
                                ["benchmark_uploads.tenant_id", "benchmark_uploads.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_benchmark_data_upload_id", "benchmark_data", ["upload_id"])
    for table in ("benchmark_uploads", "benchmark_data"):
        op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
        if op.get_context().dialect.name == "postgresql":
            condition = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer"
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"CREATE POLICY tenant_scope ON {table} USING ({condition}) WITH CHECK ({condition})")


def downgrade():
    op.drop_table("benchmark_data")
    op.drop_table("benchmark_uploads")
