"""instance odoo login and models

Revision ID: f651ad3cea8d
Revises: f7c1b2d3e4a5
Create Date: 2026-11-16 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f651ad3cea8d'
down_revision: Union[str, Sequence[str], None] = 'f7c1b2d3e4a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('instance_models',
    sa.Column('instance_id', sa.Integer(), nullable=False),
    sa.Column('model', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=True),
    sa.Column('source', sa.String(), nullable=False),
    sa.Column('is_available', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.CheckConstraint("source IN ('sync', 'manual')", name=op.f('ck_instance_models_source')),
    sa.ForeignKeyConstraint(['instance_id'], ['instances.id'], name=op.f('fk_instance_models_instance_id_instances'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_instance_models')),
    sa.UniqueConstraint('instance_id', 'model', name=op.f('uq_instance_models_instance_id'))
    )
    op.create_index(op.f('ix_instance_models_instance_id'), 'instance_models', ['instance_id'], unique=False)
    op.add_column('instances', sa.Column('odoo_login', sa.String(), nullable=True))
    op.add_column('instances', sa.Column('models_synced_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('instances', sa.Column('models_sync_error', sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('instances', 'models_sync_error')
    op.drop_column('instances', 'models_synced_at')
    op.drop_column('instances', 'odoo_login')
    op.drop_index(op.f('ix_instance_models_instance_id'), table_name='instance_models')
    op.drop_table('instance_models')
