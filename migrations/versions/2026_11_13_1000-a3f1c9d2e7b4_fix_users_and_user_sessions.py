"""fix users.password_hash and user_sessions datetime columns

Revision ID: a3f1c9d2e7b4
Revises: 5db6bd1356e4
Create Date: 2026-11-13 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3f1c9d2e7b4'
down_revision: Union[str, Sequence[str], None] = '5db6bd1356e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_user_sessions(datetime_type, ondelete) -> None:
    op.create_table('user_sessions',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(), nullable=False),
    sa.Column('created_at', datetime_type, nullable=False),
    sa.Column('expires_at', datetime_type, nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_sessions_user_id_users'), ondelete=ondelete),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_sessions')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_user_sessions_token_hash'))
    )


def upgrade() -> None:
    """Upgrade schema."""
    # Rename (not drop + add) so existing password hashes are kept.
    op.alter_column('users', 'password', new_column_name='password_hash')

    # Sessions are disposable: recreate the table instead of casting
    # integer columns to timestamptz.
    op.drop_table('user_sessions')
    _create_user_sessions(sa.DateTime(timezone=True), ondelete='CASCADE')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('user_sessions')
    _create_user_sessions(sa.Integer(), ondelete=None)
    op.alter_column('users', 'password_hash', new_column_name='password')
