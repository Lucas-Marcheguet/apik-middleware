import base64
import binascii
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import fields
from datetime import datetime
from typing import Literal

from fastapi import Depends, Request
from sqlalchemy import (
    ColumnElement,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
    tuple_,
)
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.instance import InstanceModel
from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel
from domain.call_log import (
    COUNT_CAP,
    PAGE_SIZE,
    CallLogEntry,
    CallLogRepository,
    CallPayload,
    CallRecord,
    TOP_ERRORS,
    LogBucket,
    LogFilters,
    LogPage,
    LogScope,
    LogStats,
)
from domain.errors import InvalidCursor, LogQueryTimeout

from .base import SqlBaseRepository

_RECORD_FIELDS = [f.name for f in fields(CallRecord)]
_STREAM_BATCH = 1000
# SQL constants per granularity, picked from a fixed map: nothing is spliced
# from input, and the same literal in SELECT and GROUP BY keeps them equal.
_BUCKET_UNITS = {"hour": literal_column("'hour'"), "day": literal_column("'day'")}
_BUCKET_STEPS = {
    "hour": literal_column("interval '1 hour'"),
    "day": literal_column("interval '1 day'"),
}
QUERY_CANCELED = "57014"  # SQLSTATE: statement_timeout reached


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


def _visible(scope: LogScope) -> ColumnElement[bool]:
    """The visibility rule. An empty scope matches nothing."""
    c = CallLogModel
    branches: list[ColumnElement[bool]] = []
    if scope.admin_instance_ids:
        branches.append(c.instance_id.in_(scope.admin_instance_ids))
    if scope.member_app_ids:
        branches.append(c.app_id.in_(scope.member_app_ids))
    return or_(*branches) if branches else false()


def _conditions(f: LogFilters) -> list[ColumnElement[bool]]:
    c = CallLogModel
    conditions: list[ColumnElement[bool]] = [
        _visible(f.scope),
        c.created_at >= f.date_from,
        c.created_at < f.date_to,
    ]
    if f.instance_ids is not None:
        conditions.append(c.instance_id.in_(f.instance_ids))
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


def _to_entry(
    model: CallLogModel, instance_name: str, payload: CallPayload | None = None
) -> CallLogEntry:
    return CallLogEntry(
        **{name: getattr(model, name) for name in _RECORD_FIELDS},
        id=model.id,
        has_payload=model.has_payload,
        instance_name=instance_name,
        payload=payload,
    )


class SqlCallLogRepository(SqlBaseRepository):
    def __init__(self, session: AsyncSession, timeout_ms: int | None = None):
        super().__init__(session)
        self.timeout_ms = timeout_ms

    @asynccontextmanager
    async def _read_guard(self):
        """Read paths: cap the statements of this transaction, and turn the
        Postgres cancellation into a domain error."""
        if self.timeout_ms is not None:
            # set_config(..., is_local=true) is SET LOCAL with a bound value.
            await self.db_session.execute(
                select(func.set_config("statement_timeout", str(int(self.timeout_ms)), True))
            )
        try:
            yield
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == QUERY_CANCELED:
                raise LogQueryTimeout() from exc
            raise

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
        async with self._read_guard():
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
            rows = (
                await self.db_session.execute(
                    select(c, InstanceModel.name)
                    .join(InstanceModel, InstanceModel.id == c.instance_id)
                    .where(*page_conditions)
                    .order_by(c.created_at.desc(), c.id.desc())
                    .limit(limit + 1)
                )
            ).all()
            page = rows[:limit]
            next_cursor = (
                encode_cursor(page[-1][0].created_at, page[-1][0].id)
                if len(rows) > limit
                else None
            )
            total = total or 0
            return LogPage(
                items=[_to_entry(m, name) for m, name in page],
                next_cursor=next_cursor,
                count=min(total, COUNT_CAP),
                count_capped=total > COUNT_CAP,
            )

    async def get(self, log_id: int) -> CallLogEntry | None:  # type: ignore[override]
        c = CallLogModel
        row = (
            await self.db_session.execute(
                select(c, InstanceModel.name)
                .join(InstanceModel, InstanceModel.id == c.instance_id)
                .where(c.id == log_id)
            )
        ).first()
        if row is None:
            return None
        model, instance_name = row
        payload = None
        if model.has_payload:
            payload_row = await self.db_session.get(CallLogPayloadModel, model.id)
            if payload_row is not None:
                payload = CallPayload(
                    request_body=payload_row.request_body or "",
                    response_body=payload_row.response_body or "",
                    request_truncated=payload_row.request_truncated,
                    response_truncated=payload_row.response_truncated,
                )
        return _to_entry(model, instance_name, payload)

    async def stream(self, filters: LogFilters) -> AsyncIterator[CallLogEntry]:
        c = CallLogModel
        async with self._read_guard():
            result = await self.db_session.stream(
                select(c, InstanceModel.name)
                .join(InstanceModel, InstanceModel.id == c.instance_id)
                .where(*_conditions(filters))
                .order_by(c.created_at.desc(), c.id.desc())
                .execution_options(yield_per=_STREAM_BATCH)
            )
            async for model, name in result:
                yield _to_entry(model, name)

    async def stats(
        self, filters: LogFilters, bucket: Literal["hour", "day"], tz: str
    ) -> LogStats:
        async with self._read_guard():
            return await self._stats(filters, bucket, tz)

    async def _stats(
        self, filters: LogFilters, bucket: Literal["hour", "day"], tz: str
    ) -> LogStats:
        c = CallLogModel
        conditions = _conditions(filters)
        db = self.db_session
        is_error = c.status >= 300

        count, error_count, p50 = (
            await db.execute(
                select(
                    func.count(),
                    func.count().filter(is_error),
                    func.round(
                        func.percentile_cont(0.5).within_group(c.duration_ms)
                    ),
                ).where(*conditions)
            )
        ).one()

        unit = _BUCKET_UNITS[bucket]
        step = _BUCKET_STEPS[bucket]
        if bucket == "hour":
            # Instants (timestamptz): every real hour is one bucket, including
            # the repeated hour of a DST fall-back and none for a skipped one.
            start = func.date_trunc(unit, c.created_at, tz)
            first = func.date_trunc(unit, filters.date_from, tz)
            last = filters.date_to
            to_instant = lambda col: col  # noqa: E731
        else:
            # Local wall clock: buckets start at local midnight whatever the
            # day length, then are converted back to instants.
            start = func.date_trunc(unit, func.timezone(tz, c.created_at))
            first = func.date_trunc(unit, func.timezone(tz, filters.date_from))
            last = func.timezone(tz, filters.date_to)
            to_instant = lambda col: func.timezone(tz, col)  # noqa: E731
        counts = (
            select(
                start.label("start"),
                func.count().filter(~is_error).label("success"),
                func.count().filter(is_error).label("error"),
            )
            .where(*conditions)
            .group_by(start)
            .subquery()
        )
        gen = select(
            func.generate_series(first, last, step).label("start")
        ).subquery("series")
        series = gen.c.start
        rows = (
            await db.execute(
                select(
                    to_instant(series),
                    func.coalesce(counts.c.success, 0),
                    func.coalesce(counts.c.error, 0),
                )
                .select_from(gen)
                .outerjoin(counts, counts.c.start == series)
                .where(series < last)
                .order_by(series)
            )
        ).all()

        top = (
            await db.execute(
                select(c.error_name, func.count().label("n"))
                .where(*conditions, is_error, c.error_name.is_not(None))
                .group_by(c.error_name)
                .order_by(func.count().desc(), c.error_name)
                .limit(TOP_ERRORS)
            )
        ).all()

        return LogStats(
            count=count,
            error_count=error_count,
            p50_duration_ms=None if p50 is None else int(p50),
            bucket=bucket,
            buckets=[LogBucket(start, success, error) for start, success, error in rows],
            top_errors=[(name, n) for name, n in top],
        )


def get_call_log_repository(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> CallLogRepository:
    timeout_ms = request.app.state.settings.log_query_timeout_ms
    return SqlCallLogRepository(session, timeout_ms)
