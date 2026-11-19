from datetime import datetime

from sqlalchemy import ARRAY, BigInteger, Computed, DateTime, ForeignKey, Identity, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from . import BaseModel, EncryptedString


class CallLogModel(BaseModel):
    """One call through /json/2 (metadata only).

    The table is partitioned by month and created by hand in its migration
    (autogenerate cannot express partitioning): this mapping only serves
    inserts and selects, it is NOT the source of truth for the DDL. The
    generated `search_text` column and the indexes live in the migration.
    """

    __tablename__ = "call_logs"

    # The PK must contain the partition key: (created_at, id). `id` is
    # redeclared (identity) because the inherited one is a plain serial PK.
    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    instance_id: Mapped[int] = mapped_column(ForeignKey("instances.id", ondelete="CASCADE"))
    # No FKs: the history outlives deleted apps and keys.
    app_id: Mapped[int] = mapped_column()
    api_key_id: Mapped[int] = mapped_column()
    app_name: Mapped[str] = mapped_column()
    key_prefix: Mapped[str] = mapped_column()
    model: Mapped[str] = mapped_column()
    method: Mapped[str] = mapped_column()
    status: Mapped[int] = mapped_column()
    duration_ms: Mapped[int] = mapped_column()
    ids_count: Mapped[int | None] = mapped_column()
    param_names: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    request_bytes: Mapped[int] = mapped_column()
    response_bytes: Mapped[int] = mapped_column()
    error_name: Mapped[str | None] = mapped_column()
    error_message: Mapped[str | None] = mapped_column()
    has_payload: Mapped[bool] = mapped_column(default=False, server_default=false())
    # GENERATED ALWAYS ... STORED: the ORM never writes it, only reads it back.
    search_text: Mapped[str] = mapped_column(
        Text,
        Computed(
            "lower(model || ' ' || method || ' ' || app_name || ' ' || "
            "coalesce(error_name, '') || ' ' || coalesce(error_message, ''))",
            persisted=True,
        ),
    )


class CallLogPayloadModel(BaseModel):
    """Encrypted bodies of a call made during an app's debug window.

    `log_id` points at call_logs.id without an FK (call_logs is partitioned and
    its id alone is not unique-constrained across partitions).
    """

    __tablename__ = "call_log_payloads"

    id = None  # type: ignore[assignment]  # PK is log_id
    log_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    request_body: Mapped[str | None] = mapped_column(EncryptedString())
    response_body: Mapped[str | None] = mapped_column(EncryptedString())
    request_truncated: Mapped[bool] = mapped_column(default=False, server_default=false())
    response_truncated: Mapped[bool] = mapped_column(default=False, server_default=false())
