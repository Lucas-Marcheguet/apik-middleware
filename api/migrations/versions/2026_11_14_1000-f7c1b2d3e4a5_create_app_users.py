"""create app_users

Revision ID: f7c1b2d3e4a5
Revises: e6b0a4c8d3f2
Create Date: 2026-11-14 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f7c1b2d3e4a5'
down_revision: Union[str, Sequence[str], None] = 'e6b0a4c8d3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('app_users',
    sa.Column('app_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['app_id'], ['apps.id'], name=op.f('fk_app_users_app_id_apps'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_app_users_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('app_id', 'user_id', name=op.f('pk_app_users'))
    )
    op.create_index(op.f('ix_app_users_user_id'), 'app_users', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_app_users_user_id'), table_name='app_users')
    op.drop_table('app_users')
