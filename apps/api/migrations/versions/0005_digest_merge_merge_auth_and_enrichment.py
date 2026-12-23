"""Merge auth and enrichment

Revision ID: 0005_digest_merge
Revises: 0004_auth, 0004_enrichment
Create Date: 2026-12-23 15:01:44.995315

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0005_digest_merge'
down_revision: Union[str, Sequence[str], None] = ('0004_auth', '0004_enrichment')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
