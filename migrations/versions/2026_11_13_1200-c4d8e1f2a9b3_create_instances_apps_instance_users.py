"""create instances, apps and instance_users; index user_sessions.user_id

Revision ID: c4d8e1f2a9b3
Revises: b7e2d4f8a1c6
Create Date: 2026-11-13 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4d8e1f2a9b3'
down_revision: Union[str, Sequence[str], None] = 'b7e2d4f8a1c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('instances',
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('odoo_db', sa.String(), nullable=False),
    sa.Column('url', sa.String(), nullable=False),
    # EncryptedString(512) in the model: Fernet ciphertext stored as VARCHAR.
    sa.Column('api_key', sa.String(length=512), nullable=False),
    sa.Column('api_type', sa.String(), nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_instances')),
    sa.UniqueConstraint('name', name=op.f('uq_instances_name'))
    )
    op.create_table('apps',
    sa.Column('instance_id', sa.Integer(), nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['instance_id'], ['instances.id'], name=op.f('fk_apps_instance_id_instances'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_apps'))
    )
    op.create_index(op.f('ix_apps_instance_id'), 'apps', ['instance_id'], unique=False)
    op.create_table('instance_users',
    sa.Column('instance_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['instance_id'], ['instances.id'], name=op.f('fk_instance_users_instance_id_instances'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_instance_users_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('instance_id', 'user_id', name=op.f('pk_instance_users'))
    )
    op.create_index(op.f('ix_instance_users_user_id'), 'instance_users', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_sessions_user_id'), 'user_sessions', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_user_sessions_user_id'), table_name='user_sessions')
    op.drop_index(op.f('ix_instance_users_user_id'), table_name='instance_users')
    op.drop_table('instance_users')
    op.drop_index(op.f('ix_apps_instance_id'), table_name='apps')
    op.drop_table('apps')
    op.drop_table('instances')
