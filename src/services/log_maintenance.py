"""Daily maintenance of the call logs: partitions ahead, retention, payload purge."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from adapters.sqlalchemy.partitions import (
    drop_partition,
    ensure_partitions,
    list_partitions,
    next_month_start,
)
from config.settings import Settings

_logger = logging.getLogger(__name__)

LOG_MAINTENANCE_LOCK = 0x61706B6C
_INTERVAL_SECONDS = 24 * 3600


@dataclass
class MaintenanceResult:
    skipped: bool = False
    created: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    rows_deleted: int = 0
    payloads_deleted: int = 0


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def run_log_maintenance(
    session_factory, settings: Settings, now: datetime
) -> MaintenanceResult:
    """One maintenance pass in a single transaction, guarded by an advisory lock
    so that only one runner (e.g. one worker process) does the work."""
    now = now.astimezone(timezone.utc)
    limit = now - timedelta(days=settings.log_retention_days)
    payload_limit = now - timedelta(days=settings.log_payload_retention_days)

    async with session_factory() as session:
        locked = await session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"),
            {"key": LOG_MAINTENANCE_LOCK},
        )
        if not locked:
            return MaintenanceResult(skipped=True)

        today = now.date()
        created = await ensure_partitions(session, today, _add_months(today, 2))

        dropped: list[str] = []
        for name, month in await list_partitions(session):
            upper = datetime.combine(
                next_month_start(month), datetime.min.time(), tzinfo=timezone.utc
            )
            if upper <= limit:
                dropped.append(await drop_partition(session, month))

        rows = await session.execute(
            text("DELETE FROM call_logs WHERE created_at < :limit"), {"limit": limit}
        )

        purged = await session.execute(
            text("DELETE FROM call_log_payloads WHERE created_at < :limit RETURNING log_id"),
            {"limit": payload_limit},
        )
        log_ids = [row[0] for row in purged]
        if log_ids:
            await session.execute(
                text("UPDATE call_logs SET has_payload = false WHERE id = ANY(:ids)"),
                {"ids": log_ids},
            )
        await session.commit()

    return MaintenanceResult(
        skipped=False,
        created=created,
        dropped=dropped,
        rows_deleted=rows.rowcount,
        payloads_deleted=len(log_ids),
    )


async def log_maintenance_loop(session_factory, settings: Settings) -> None:
    """Run now, then every 24 h. A failing run is logged (class only, no data)
    and the loop goes on; cancellation propagates."""
    while True:
        try:
            await run_log_maintenance(session_factory, settings, datetime.now(timezone.utc))
        except Exception as exc:
            _logger.error("Log maintenance failed: %s", type(exc).__name__)
        await asyncio.sleep(_INTERVAL_SECONDS)
