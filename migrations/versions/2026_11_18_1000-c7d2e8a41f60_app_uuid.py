"""app uuid

Revision ID: c7d2e8a41f60
Revises: a3c5e7f91b24
Create Date: 2026-11-18 10:00:00.000000

Hand-written: the column is added with `gen_random_uuid()` (built in since
PostgreSQL 13) as its default, which also fills the existing rows.

WARNING: downgrading drops the public UUIDs; upgrading again gives every app a
new UUID, which breaks integrators' URLs.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c7d2e8a41f60'
down_revision: Union[str, Sequence[str], None] = 'a3c5e7f91b24'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        "ALTER TABLE apps ADD COLUMN uuid uuid NOT NULL DEFAULT gen_random_uuid()"
    )
    op.execute("ALTER TABLE apps ADD CONSTRAINT uq_apps_uuid UNIQUE (uuid)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("ALTER TABLE apps DROP CONSTRAINT uq_apps_uuid")
    op.execute("ALTER TABLE apps DROP COLUMN uuid")
