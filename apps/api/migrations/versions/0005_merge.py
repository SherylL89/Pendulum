"""Merge the auth and enrichment branches

Revision ID: 0005_merge
Revises: 0004_auth, 0004_enrichment
"""

revision = "0005_merge"
down_revision = ("0004_auth", "0004_enrichment")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
