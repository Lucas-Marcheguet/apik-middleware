"""call logs

Revision ID: a3c5e7f91b24
Revises: 1e6ee80345af
Create Date: 2026-11-16 18:00:00.000000

Hand-written: autogenerate cannot express partitioning, the generated column
or the trigram index.
"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c5e7f91b24'
down_revision: Union[str, Sequence[str], None] = '1e6ee80345af'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.add_column('apps', sa.Column('debug_until', sa.DateTime(timezone=True), nullable=True))

    op.execute(
        """
        CREATE TABLE call_logs (
            id bigint GENERATED ALWAYS AS IDENTITY,
            created_at timestamptz NOT NULL,
            instance_id integer NOT NULL,
            app_id integer NOT NULL,
            api_key_id integer NOT NULL,
            app_name text NOT NULL,
            key_prefix text NOT NULL,
            model text NOT NULL,
            method text NOT NULL,
            status integer NOT NULL,
            duration_ms integer NOT NULL,
            ids_count integer,
            param_names text[],
            request_bytes integer NOT NULL,
            response_bytes integer NOT NULL,
            error_name text,
            error_message text,
            has_payload boolean NOT NULL DEFAULT false,
            search_text text GENERATED ALWAYS AS (lower(
                model || ' ' || method || ' ' || app_name || ' '
                || coalesce(error_name, '') || ' ' || coalesce(error_message, '')
            )) STORED,
            CONSTRAINT pk_call_logs PRIMARY KEY (created_at, id),
            CONSTRAINT fk_call_logs_instance_id_instances
                FOREIGN KEY (instance_id) REFERENCES instances (id) ON DELETE CASCADE
        ) PARTITION BY RANGE (created_at)
        """
    )
    op.execute(
        "CREATE INDEX ix_call_logs_instance_id_created_at "
        "ON call_logs (instance_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_call_logs_app_id_created_at ON call_logs (app_id, created_at DESC)"
    )
    op.execute("CREATE INDEX ix_call_logs_id ON call_logs (id)")
    op.execute(
        "CREATE INDEX ix_call_logs_search_text ON call_logs USING gin (search_text gin_trgm_ops)"
    )

    # Current month and the next two (UTC); the maintenance loop creates the rest.
    now = datetime.now(timezone.utc)
    for offset in range(3):
        index = now.year * 12 + now.month - 1 + offset
        start = datetime(index // 12, index % 12 + 1, 1, tzinfo=timezone.utc)
        index += 1
        end = datetime(index // 12, index % 12 + 1, 1, tzinfo=timezone.utc)
        op.execute(
            f"CREATE TABLE call_logs_{start:%Y_%m} PARTITION OF call_logs "
            f"FOR VALUES FROM ('{start.isoformat()}') TO ('{end.isoformat()}')"
        )

    op.create_table('call_log_payloads',
    sa.Column('log_id', sa.BigInteger(), autoincrement=False, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('request_body', sa.String(), nullable=True),
    sa.Column('response_body', sa.String(), nullable=True),
    sa.Column('request_truncated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('response_truncated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.PrimaryKeyConstraint('log_id', name=op.f('pk_call_log_payloads'))
    )
    op.create_index(op.f('ix_call_log_payloads_created_at'), 'call_log_payloads', ['created_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_call_log_payloads_created_at'), table_name='call_log_payloads')
    op.drop_table('call_log_payloads')
    # Dropping the parent drops its partitions and their indexes.
    op.execute("DROP TABLE call_logs")
    op.drop_column('apps', 'debug_until')
    # pg_trgm is left in place: other database objects may depend on it.
