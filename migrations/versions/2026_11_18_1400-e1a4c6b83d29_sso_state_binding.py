"""sso state browser binding

Revision ID: e1a4c6b83d29
Revises: d9e3f5a72b18
Create Date: 2026-11-18 14:00:00.000000

States live ten minutes: pending logins are dropped instead of backfilled.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1a4c6b83d29'
down_revision: Union[str, Sequence[str], None] = 'd9e3f5a72b18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("DELETE FROM sso_states")
    op.add_column('sso_states', sa.Column('binding_hash', sa.String(), nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('sso_states', 'binding_hash')
