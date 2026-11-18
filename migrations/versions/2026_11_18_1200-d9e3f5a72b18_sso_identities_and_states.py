"""sso identities and states

Revision ID: d9e3f5a72b18
Revises: c7d2e8a41f60
Create Date: 2026-11-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd9e3f5a72b18'
down_revision: Union[str, Sequence[str], None] = 'c7d2e8a41f60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column('users', 'password_hash', existing_type=sa.String(), nullable=True)
    op.create_table('user_identities',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('provider_id', sa.String(), nullable=False),
    sa.Column('subject', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_identities_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_identities')),
    sa.UniqueConstraint('provider_id', 'subject', name=op.f('uq_user_identities_provider_id'))
    )
    op.create_index(op.f('ix_user_identities_user_id'), 'user_identities', ['user_id'], unique=False)
    op.create_table('sso_states',
    sa.Column('state_hash', sa.String(), nullable=False),
    sa.Column('provider_id', sa.String(), nullable=False),
    sa.Column('nonce', sa.String(), nullable=False),
    sa.Column('code_verifier', sa.String(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_sso_states')),
    sa.UniqueConstraint('state_hash', name=op.f('uq_sso_states_state_hash'))
    )
    op.create_index(op.f('ix_sso_states_expires_at'), 'sso_states', ['expires_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema.

    WARNING: users created by single sign-on have no password: they are deleted
    (with their identities and sessions) so that password_hash can be NOT NULL again.
    """
    op.drop_index(op.f('ix_sso_states_expires_at'), table_name='sso_states')
    op.drop_table('sso_states')
    op.drop_index(op.f('ix_user_identities_user_id'), table_name='user_identities')
    op.drop_table('user_identities')
    op.execute("DELETE FROM users WHERE password_hash IS NULL")
    op.alter_column('users', 'password_hash', existing_type=sa.String(), nullable=False)
