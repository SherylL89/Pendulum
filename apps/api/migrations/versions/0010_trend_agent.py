"""Trend agent: reports with evidence, the model call log, and the text search index

Revision ID: 0010_trend_agent
Revises: 0009_dashboard_v2
"""

from alembic import op
import sqlalchemy as sa

revision = "0010_trend_agent"
down_revision = "0009_dashboard_v2"
branch_labels = depends_on = None

TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::integer"


def _is_postgres():
    return op.get_context().dialect.name == "postgresql"


def upgrade():
    op.create_table(
        "trend_reports_v2",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("progress", sa.Text(), nullable=False, server_default=""),
        sa.Column("model", sa.Text()),
        sa.Column("content", sa.JSON()),
        sa.Column("tool_calls", sa.JSON()),
        sa.Column("tokens_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('queued','running','complete','failed')", name="ck_trend_reports_v2_status"),
    )
    op.create_index("ix_trend_reports_v2_tenant_id", "trend_reports_v2", ["tenant_id"])
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id")),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("trend_reports_v2.id")),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost", sa.Numeric(12, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_llm_calls_created_at", "llm_calls", ["created_at"])
    op.create_table(
        "text_embeddings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ref_id", sa.Integer(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("vector", sa.JSON(), nullable=False),
        sa.UniqueConstraint("tenant_id", "kind", "ref_id", name="uq_text_embeddings_tenant_id_kind_ref_id"),
    )
    op.create_index("ix_text_embeddings_tenant_id", "text_embeddings", ["tenant_id"])

    if _is_postgres():
        # Calls made for no tenant (enrichment) are visible and writable only without a scope.
        for table, test in (("trend_reports_v2", f"tenant_id = {TENANT}"),
                            ("text_embeddings", f"tenant_id = {TENANT}"),
                            ("llm_calls", f"tenant_id IS NOT DISTINCT FROM {TENANT}")):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"CREATE POLICY tenant_scope ON {table} USING ({test}) WITH CHECK ({test})")
        # The daily cap covers all tenants, which a scoped session cannot see. Only a total leaves.
        op.execute("CREATE FUNCTION llm_spend_since(since timestamptz) RETURNS numeric LANGUAGE sql STABLE "
                   "SECURITY DEFINER SET search_path = pg_catalog AS "
                   "'SELECT coalesce(sum(cost), 0) FROM public.llm_calls WHERE created_at >= since'")
        op.execute("REVOKE ALL ON FUNCTION llm_spend_since(timestamptz) FROM PUBLIC")


def downgrade():
    if _is_postgres():
        op.execute("DROP FUNCTION llm_spend_since(timestamptz)")
    op.drop_table("text_embeddings")
    op.drop_table("llm_calls")
    op.drop_table("trend_reports_v2")
