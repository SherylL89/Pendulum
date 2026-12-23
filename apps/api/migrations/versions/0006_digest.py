"""Tenant watchlists and email opt-out."""
from alembic import op
import sqlalchemy as sa

revision = "0006_digest"
down_revision = "0005_merge"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("digest_unsubscribed", sa.Boolean,
                                     server_default=sa.false(), nullable=False))
    op.create_table("watchlists",
                    sa.Column("id", sa.Integer, primary_key=True),
                    sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
                    sa.Column("active", sa.Boolean, server_default=sa.true(), nullable=False))
    op.create_index("ix_watchlists_tenant_id", "watchlists", ["tenant_id"])
    op.create_table("watchlist_sources",
                    sa.Column("watchlist_id", sa.Integer, sa.ForeignKey("watchlists.id"), primary_key=True),
                    sa.Column("source_id", sa.Integer, sa.ForeignKey("sources.id"), primary_key=True))
    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE watchlists ENABLE ROW LEVEL SECURITY")
        op.execute("""CREATE POLICY tenant_scope ON watchlists USING
            (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::integer)""")
        op.execute("ALTER TABLE watchlist_sources ENABLE ROW LEVEL SECURITY")
        op.execute("""CREATE POLICY tenant_scope ON watchlist_sources USING
            (EXISTS (SELECT 1 FROM watchlists WHERE id = watchlist_id))""")
        # Cron only needs IDs to open ordinary scoped sessions, never a global user query.
        op.execute("""CREATE FUNCTION digest_tenant_ids() RETURNS SETOF integer
            LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
            AS 'SELECT id FROM public.tenants'""")
        op.execute("REVOKE ALL ON FUNCTION digest_tenant_ids() FROM PUBLIC")


def downgrade():
    if op.get_context().dialect.name == "postgresql":
        op.execute("DROP FUNCTION digest_tenant_ids()")
    op.drop_table("watchlist_sources")
    op.drop_table("watchlists")
    op.drop_column("users", "digest_unsubscribed")
