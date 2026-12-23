"""Record which inputs produced each product's normalized values

Revision ID: 0004_enrichment
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_enrichment"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("enrichment_inputs", sa.JSON))


def downgrade() -> None:
    op.drop_column("products", "enrichment_inputs")
