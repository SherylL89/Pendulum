"""Name watchlists; give every team an admin

Until now signups were members and nobody managed a team. The first account that can log in
becomes admin wherever no admin can. This grants no operator access: /admin/* also requires
the tenant in OPERATOR_TENANT_ID.

Revision ID: 0010_tenancy
Revises: 0009_dashboard_v2
"""

from alembic import op
import sqlalchemy as sa

revision = "0010_tenancy"
down_revision = "0009_dashboard_v2"
branch_labels = depends_on = None


def upgrade():
    op.add_column("watchlists", sa.Column("name", sa.String(120), nullable=False, server_default="My watchlist"))
    op.execute("""UPDATE users SET role = 'admin' WHERE id IN (
        SELECT MIN(id) FROM users WHERE password_hash IS NOT NULL AND tenant_id NOT IN (
            SELECT tenant_id FROM users WHERE role = 'admin' AND password_hash IS NOT NULL)
        GROUP BY tenant_id)""")


def downgrade():
    # The code before this revision treats every admin as an operator.
    op.execute("UPDATE users SET role = 'member' WHERE role = 'admin'")
    op.drop_column("watchlists", "name")
