"""resync id sequences after manual id assignment

Ids used to be computed in Python (max(id) + 1), which never advanced the
SERIAL sequences. Move each sequence past the current max(id) so that
database-generated ids do not collide with existing rows.

Revision ID: b7e2d4f8a1c6
Revises: a3f1c9d2e7b4
Create Date: 2026-11-13 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b7e2d4f8a1c6'
down_revision: Union[str, Sequence[str], None] = 'a3f1c9d2e7b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("users", "user_sessions")


def upgrade() -> None:
    """Upgrade schema."""
    for table in TABLES:
        # is_called=false: the next nextval() returns exactly max(id) + 1 (1 if empty).
        op.execute(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
            f"COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)"
        )


def downgrade() -> None:
    """Downgrade schema."""
    # Nothing to undo: a sequence ahead of max(id) is harmless.
