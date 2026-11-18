import csv
import io
from collections.abc import AsyncIterator, Callable
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from domain.access import Role
from domain.app import AppRepository
from domain.call_log import (
    CallLogEntry,
    CallLogRepository,
    LogFilters,
    LogPage,
    STATS_HOURLY_MAX,
    STATS_MAX_RANGE,
    LogScope,
    LogStats,
)
from domain.errors import InvalidLogRange, LogNotFound, LogStatsRangeTooLong
from domain.instance import InstanceRepository
from domain.user import User

CSV_COLUMNS = [
    "created_at",
    "instance_name",
    "app_id",
    "app_name",
    "key_prefix",
    "model",
    "method",
    "status",
    "duration_ms",
    "ids_count",
    "param_names",
    "request_bytes",
    "response_bytes",
    "error_name",
    "error_message",
]
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe(value: str | None) -> str:
    """Spreadsheets run cells that start with these characters as formulas."""
    if not value:
        return ""
    return f"'{value}" if value.startswith(_FORMULA_PREFIXES) else value


def _csv_line(cells: list) -> str:
    buffer = io.StringIO()
    csv.writer(buffer).writerow(cells)
    return buffer.getvalue()


def csv_row(entry: CallLogEntry, tz: ZoneInfo) -> str:
    """One CSV line: metadata only, never the bodies."""
    return _csv_line(
        [
            entry.created_at.astimezone(tz).isoformat(),
            _safe(entry.instance_name),
            entry.app_id,
            _safe(entry.app_name),
            _safe(entry.key_prefix),
            _safe(entry.model),
            _safe(entry.method),
            entry.status,
            entry.duration_ms,
            "" if entry.ids_count is None else entry.ids_count,
            _safe(";".join(entry.param_names or [])),
            entry.request_bytes,
            entry.response_bytes,
            _safe(entry.error_name),
            _safe(entry.error_message),
        ]
    )


class CallLogService:
    """Browsing call logs across every instance the user can see. Admins see
    whole instances; members see the entries of their apps; the rest is
    invisible (an empty scope matches nothing)."""

    def __init__(
        self,
        instances: InstanceRepository,
        apps: AppRepository,
        logs: CallLogRepository,
        session_factory: async_sessionmaker[AsyncSession],
        repository_factory: Callable[[AsyncSession], CallLogRepository],
    ):
        self.instances = instances
        self.apps = apps
        self.logs = logs
        self.session_factory = session_factory
        self.repository_factory = repository_factory

    async def scope(self, user: User) -> LogScope:
        admin_ids = frozenset(
            instance.id
            for instance, role in await self.instances.list_visible(user.id)
            if role == Role.ADMIN
        )
        # list_visible also returns every app of the admin instances: those
        # are already covered by admin_ids.
        member_ids = frozenset(
            app.id
            for app in await self.apps.list_visible(user.id)
            if app.instance_id not in admin_ids
        )
        return LogScope(admin_ids, member_ids)

    async def _scoped(self, user: User, filters: LogFilters) -> LogFilters:
        if filters.date_from > filters.date_to:
            raise InvalidLogRange()
        filters.scope = await self.scope(user)
        return filters

    async def search(self, user: User, filters: LogFilters, cursor: str | None) -> LogPage:
        filters = await self._scoped(user, filters)
        return await self.logs.search(filters, cursor)

    async def stats(self, user: User, filters: LogFilters, tz: str) -> LogStats:
        """Totals, median, buckets and top errors over the same scope and
        filters as `search`. `tz` is the IANA name buckets are aligned on."""
        filters = await self._scoped(user, filters)
        span = filters.date_to - filters.date_from
        if span > STATS_MAX_RANGE:
            raise LogStatsRangeTooLong()
        bucket = "hour" if span <= STATS_HOURLY_MAX else "day"
        return await self.logs.stats(filters, bucket, tz)

    async def get(self, user: User, log_id: int) -> CallLogEntry:
        scope = await self.scope(user)
        entry = await self.logs.get(log_id)
        if entry is None or not (
            entry.instance_id in scope.admin_instance_ids
            or entry.app_id in scope.member_app_ids
        ):
            raise LogNotFound()
        if entry.instance_id not in scope.admin_instance_ids:
            entry.payload = None  # bodies are for admins only
        return entry

    async def export(
        self, user: User, filters: LogFilters, tz: ZoneInfo
    ) -> AsyncIterator[str]:
        """CSV lines. The scope is computed here, before the response starts;
        the stream then reads on its own session, closed when it ends or is
        cancelled (the request's session may be gone by then)."""
        filters = await self._scoped(user, filters)
        return self._export_lines(filters, tz)

    async def _export_lines(self, filters: LogFilters, tz: ZoneInfo) -> AsyncIterator[str]:
        yield _csv_line(CSV_COLUMNS)
        async with self.session_factory() as session:
            async for entry in self.repository_factory(session).stream(filters):
                yield csv_row(entry, tz)
