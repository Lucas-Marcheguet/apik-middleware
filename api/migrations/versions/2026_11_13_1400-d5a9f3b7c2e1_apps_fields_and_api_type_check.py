"""apps.name / apps.is_active; restrict instances.api_type to xmlrpc / json-2

Revision ID: d5a9f3b7c2e1
Revises: c4d8e1f2a9b3
Create Date: 2026-11-13 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5a9f3b7c2e1'
down_revision: Union[str, Sequence[str], None] = 'c4d8e1f2a9b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # No server default for name: fails if apps already has rows (the table was
    # created empty by the previous revision).
    op.add_column('apps', sa.Column('name', sa.String(), nullable=False))
    op.add_column('apps', sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False))
    # Not detected by autogenerate: keep in sync with domain.instance.ApiType.
    op.create_check_constraint(
        op.f('ck_instances_api_type'), 'instances', "api_type IN ('xmlrpc', 'json-2')"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f('ck_instances_api_type'), 'instances', type_='check')
    op.drop_column('apps', 'is_active')
    op.drop_column('apps', 'name')
