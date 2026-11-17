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
)
from domain.errors import InvalidLogRange, LogNotFound
from domain.user import User

from .access import AccessService

CSV_COLUMNS = [
    "created_at",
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
    """Browsing call logs. Admins see the whole instance; a member sees the
    entries of the apps they belong to; anybody else gets a 404."""

    def __init__(
        self,
        access: AccessService,
        apps: AppRepository,
        logs: CallLogRepository,
        session_factory: async_sessionmaker[AsyncSession],
        repository_factory: Callable[[AsyncSession], CallLogRepository],
    ):
        self.access = access
        self.apps = apps
        self.logs = logs
        self.session_factory = session_factory
        self.repository_factory = repository_factory

    async def _scoped(self, user: User, filters: LogFilters) -> tuple[LogFilters, Role]:
        if filters.date_from > filters.date_to:
            raise InvalidLogRange()
        _, role = await self.access.instance(user, filters.instance_id)
        if role == Role.ADMIN:
            return filters, role
        apps = await self.apps.list_for_member(filters.instance_id, user.id)
        filters.app_ids = [app.id for app in apps]  # empty = no visible app
        return filters, role

    async def search(self, user: User, filters: LogFilters, cursor: str | None) -> LogPage:
        filters, _ = await self._scoped(user, filters)
        return await self.logs.search(filters, cursor)

    async def get(self, user: User, instance_id: int, log_id: int) -> CallLogEntry:
        _, role = await self.access.instance(user, instance_id)
        entry = await self.logs.get(instance_id, log_id)
        if entry is None:
            raise LogNotFound()
        if role != Role.ADMIN:
            if not await self.apps.is_member(entry.app_id, user.id):
                raise LogNotFound()
            entry.payload = None  # bodies are for admins only
        return entry

    async def export(
        self, user: User, filters: LogFilters, tz: ZoneInfo
    ) -> AsyncIterator[str]:
        """CSV lines. Access is checked here, before the response starts; the
        stream then reads on its own session, closed when it ends or is
        cancelled (the request's session may be gone by then)."""
        filters, _ = await self._scoped(user, filters)
        return self._export_lines(filters, tz)

    async def _export_lines(self, filters: LogFilters, tz: ZoneInfo) -> AsyncIterator[str]:
        yield _csv_line(CSV_COLUMNS)
        async with self.session_factory() as session:
            async for entry in self.repository_factory(session).stream(filters):
                yield csv_row(entry, tz)


