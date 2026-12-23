"""Isolate legacy private records in one tenant. Existing accounts cannot log in."""

from alembic import op
import sqlalchemy as sa

revision = "0004_auth"
down_revision = "0003"
branch_labels = None
depends_on = None

PRIVATE = ("users", "preferences", "collections", "v1_newsletters", "trend_reports")


def upgrade():
    op.create_table("tenants", sa.Column("id", sa.Integer, primary_key=True))
    op.execute("INSERT INTO tenants DEFAULT VALUES")
    for table in PRIVATE:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("tenant_id", sa.Integer, nullable=False, server_default="1"))
            batch.create_foreign_key(f"fk_{table}_tenant", "tenants", ["tenant_id"], ["id"])
            batch.create_index(f"ix_{table}_tenant_id", ["tenant_id"])
            if table == "users":
                batch.add_column(sa.Column("password_hash", sa.String(60)))
                batch.create_check_constraint("user_role", "role IN ('admin','member','viewer')")
        with op.batch_alter_table(table) as batch:
            batch.alter_column("tenant_id", existing_type=sa.Integer, server_default=None)

    if op.get_context().dialect.name == "postgresql":
        for table in (*PRIVATE, "tenants"):
            key = "id" if table == "tenants" else "tenant_id"
            condition = f"{key} = NULLIF(current_setting('app.tenant_id', true), '')::integer"
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"CREATE POLICY tenant_scope ON {table} USING ({condition}) WITH CHECK ({condition})")
        # Login precedes tenant discovery. Allow only the supplied email in this transaction.
        op.execute("""CREATE POLICY login_lookup ON users FOR SELECT USING (
            NULLIF(current_setting('app.tenant_id', true), '') IS NULL
            AND email = NULLIF(current_setting('app.login_email', true), '')
        )""")


def downgrade():
    for table in reversed(PRIVATE):
        if op.get_context().dialect.name == "postgresql":
            if table == "users":
                op.execute("DROP POLICY login_lookup ON users")
            op.execute(f"DROP POLICY tenant_scope ON {table}")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_tenant_id")
            batch.drop_constraint(f"fk_{table}_tenant", type_="foreignkey")
            batch.drop_column("tenant_id")
            if table == "users":
                batch.drop_constraint("user_role", type_="check")
                batch.drop_column("password_hash")
    op.drop_table("tenants")
