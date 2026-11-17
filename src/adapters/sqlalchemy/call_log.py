import base64
import binascii
from collections.abc import AsyncIterator
from dataclasses import fields
from datetime import datetime

from fastapi import Depends
from sqlalchemy import ColumnElement, false, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel
from domain.call_log import (
    COUNT_CAP,
    PAGE_SIZE,
    CallLogEntry,
    CallLogRepository,
    CallPayload,
    CallRecord,
    LogFilters,
    LogPage,
)
from domain.errors import InvalidCursor

from .base import SqlBaseRepository

_RECORD_FIELDS = [f.name for f in fields(CallRecord)]
_STREAM_BATCH = 1000


def encode_cursor(created_at: datetime, log_id: int) -> str:
    return base64.urlsafe_b64encode(f"{created_at.isoformat()}|{log_id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        stamp, log_id = raw.rsplit("|", 1)
        created_at = datetime.fromisoformat(stamp)
        if created_at.tzinfo is None or not 1 <= int(log_id) <= 2**63 - 1:
            raise ValueError
        return created_at, int(log_id)
    except (ValueError, UnicodeError, binascii.Error):
        raise InvalidCursor() from None


def _like_pattern(q: str) -> str:
    escaped = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _conditions(f: LogFilters) -> list[ColumnElement[bool]]:
    c = CallLogModel
    conditions: list[ColumnElement[bool]] = [
        c.instance_id == f.instance_id,
        c.created_at >= f.date_from,
        c.created_at < f.date_to,
    ]
    if f.app_ids is not None:
        # An empty list matches nothing: never "no restriction".
        conditions.append(c.app_id.in_(f.app_ids) if f.app_ids else false())
    if f.app_id is not None:
        conditions.append(c.app_id == f.app_id)
    if f.api_key_id is not None:
        conditions.append(c.api_key_id == f.api_key_id)
    if f.model is not None:
        conditions.append(c.model == f.model)
    if f.method is not None:
        conditions.append(c.method == f.method)
    if f.outcome == "success":
        conditions.append(c.status < 300)
    elif f.outcome == "error":
        conditions.append(c.status >= 300)
    if f.status is not None:
        conditions.append(c.status == f.status)
    if f.q:
        conditions.append(c.search_text.like(_like_pattern(f.q), escape="\\"))
    return conditions


def _to_entry(model: CallLogModel, payload: CallPayload | None = None) -> CallLogEntry:
    return CallLogEntry(
        **{name: getattr(model, name) for name in _RECORD_FIELDS},
        id=model.id,
        has_payload=model.has_payload,
        payload=payload,
    )


class SqlCallLogRepository(SqlBaseRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session)

    async def add(self, record: CallRecord, payload: CallPayload | None) -> int:
        """Insert the entry and, when there is a payload, its row, in one
        transaction. Returns the entry id."""
        entry = CallLogModel(**vars(record), has_payload=payload is not None)
        self.db_session.add(entry)
        await self.db_session.flush()
        if payload is not None:
            self.db_session.add(
                CallLogPayloadModel(
                    log_id=entry.id, created_at=record.created_at, **vars(payload)
                )
            )
        await self.db_session.commit()
        return entry.id

    async def search(  # type: ignore[override]
        self, filters: LogFilters, cursor: str | None, limit: int = PAGE_SIZE
    ) -> LogPage:
        c = CallLogModel
        conditions = _conditions(filters)
        # Capped count over the full filter set (the cursor is not part of it).
        capped = select(literal(1)).select_from(c).where(*conditions).limit(COUNT_CAP + 1)
        total = await self.db_session.scalar(
            select(func.count()).select_from(capped.subquery())
        )

        page_conditions = list(conditions)
        if cursor is not None:
            page_conditions.append(
                tuple_(c.created_at, c.id) < tuple_(*decode_cursor(cursor))
            )
        # One extra row tells whether there is a next page.
        models = (
            await self.db_session.scalars(
                select(c)
                .where(*page_conditions)
                .order_by(c.created_at.desc(), c.id.desc())
                .limit(limit + 1)
            )
        ).all()
        page = models[:limit]
        next_cursor = (
            encode_cursor(page[-1].created_at, page[-1].id) if len(models) > limit else None
        )
        total = total or 0
        return LogPage(
            items=[_to_entry(m) for m in page],
            next_cursor=next_cursor,
            count=min(total, COUNT_CAP),
            count_capped=total > COUNT_CAP,
        )

    async def get(self, instance_id: int, log_id: int) -> CallLogEntry | None:  # type: ignore[override]
        c = CallLogModel
        model = await self.db_session.scalar(
            select(c).where(c.instance_id == instance_id, c.id == log_id)
        )
        if model is None:
            return None
        payload = None
        if model.has_payload:
            row = await self.db_session.get(CallLogPayloadModel, model.id)
            if row is not None:
                payload = CallPayload(
                    request_body=row.request_body or "",
                    response_body=row.response_body or "",
                    request_truncated=row.request_truncated,
                    response_truncated=row.response_truncated,
                )
        return _to_entry(model, payload)

    async def stream(self, filters: LogFilters) -> AsyncIterator[CallLogEntry]:
        c = CallLogModel
        result = await self.db_session.stream_scalars(
            select(c)
            .where(*_conditions(filters))
            .order_by(c.created_at.desc(), c.id.desc())
            .execution_options(yield_per=_STREAM_BATCH)
        )
        async for model in result:
            yield _to_entry(model)


def get_call_log_repository(
    session: AsyncSession = Depends(get_session),
) -> CallLogRepository:
    return SqlCallLogRepository(session)
