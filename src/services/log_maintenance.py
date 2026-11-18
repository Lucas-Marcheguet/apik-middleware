"""Daily maintenance of the call logs: partitions ahead, retention, payload purge."""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from adapters.sqlalchemy.partitions import (
    drop_partition,
    ensure_partitions,
    list_partitions,
    next_month_start,
)
from config.settings import Settings

_logger = logging.getLogger(__name__)

LOG_MAINTENANCE_LOCK = 0x61706B6C
# How long a partition DDL statement may wait for its ACCESS EXCLUSIVE lock on
# call_logs before giving up (the next run retries; partitions are created two
# months ahead, so a skipped run costs nothing).
DDL_LOCK_TIMEOUT = "5s"
_LOCK_NOT_AVAILABLE = "55P03"
_INTERVAL_SECONDS = 24 * 3600
_RETRY_SECONDS = 3600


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


def _is_lock_timeout(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == _LOCK_NOT_AVAILABLE


async def _ddl(conn, step) -> list[str]:
    """Run one partition DDL step in its own short transaction, waiting at most
    DDL_LOCK_TIMEOUT for the lock on call_logs. On lock timeout the step is
    skipped (logged, class only) and [] is returned."""
    try:
        async with conn.begin():
            await conn.execute(text(f"SET LOCAL lock_timeout = '{DDL_LOCK_TIMEOUT}'"))
            return await step(conn)
    except DBAPIError as exc:
        if not _is_lock_timeout(exc):
            raise
        _logger.warning(
            "Log maintenance: partition DDL skipped, retried next run: %s",
            type(exc.orig).__name__,
        )
        return []


async def run_log_maintenance(
    session_factory, settings: Settings, now: datetime
) -> MaintenanceResult:
    """One maintenance pass, guarded by a session-level advisory lock held on
    one dedicated connection, so that only one runner (e.g. one worker process)
    does the work. The work is split into short transactions so that the app
    never waits for it:

    1. create the partitions of this month and the next two;
    2. drop the partitions entirely older than the retention;
    3. delete the expired rows of the partition that straddles the limit;
    4. delete the expired payloads and clear `has_payload` on their entries.

    Steps 1 and 2 need an ACCESS EXCLUSIVE lock on call_logs: each waits at
    most DDL_LOCK_TIMEOUT for it, and is skipped on timeout (the next run
    retries). Steps 3 and 4 run in their own transactions and only take ROW
    EXCLUSIVE, which blocks neither the recorder's inserts nor log reads.

    `rows_deleted` counts the rows of step 3 only, not the rows that went away
    with a dropped partition. Returns `skipped=True` when another runner holds
    the lock.
    """
    now = now.astimezone(timezone.utc)
    limit = now - timedelta(days=settings.log_retention_days)
    payload_limit = now - timedelta(days=settings.log_payload_retention_days)
    engine = session_factory.kw["bind"]

    async with engine.connect() as conn:
        async with conn.begin():
            locked = await conn.scalar(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": LOG_MAINTENANCE_LOCK}
            )
        if not locked:
            return MaintenanceResult(skipped=True)
        try:
            today = now.date()

            async def create(c) -> list[str]:
                return await ensure_partitions(c, today, _add_months(today, 2))

            async def drop(c) -> list[str]:
                dropped = []
                for _, month in await list_partitions(c):
                    upper = datetime.combine(
                        next_month_start(month), datetime.min.time(), tzinfo=timezone.utc
                    )
                    if upper <= limit:
                        dropped.append(await drop_partition(c, month))
                return dropped

            created = await _ddl(conn, create)
            dropped = await _ddl(conn, drop)

            async with conn.begin():
                rows = await conn.execute(
                    text("DELETE FROM call_logs WHERE created_at < :limit"),
                    {"limit": limit},
                )

            async with conn.begin():
                purged = (
                    await conn.execute(
                        text(
                            "DELETE FROM call_log_payloads WHERE created_at < :limit "
                            "RETURNING log_id, created_at"
                        ),
                        {"limit": payload_limit},
                    )
                ).all()
                if purged:
                    # A payload row has its entry's created_at: bounding by it
                    # prunes the partitions the UPDATE scans.
                    stamps = [row.created_at for row in purged]
                    await conn.execute(
                        text(
                            "UPDATE call_logs SET has_payload = false "
                            "WHERE id = ANY(:ids) AND created_at >= :lo AND created_at <= :hi"
                        ),
                        {
                            "ids": [row.log_id for row in purged],
                            "lo": min(stamps),
                            "hi": max(stamps),
                        },
                    )
        finally:
            await _unlock(conn)

    return MaintenanceResult(
        skipped=False,
        created=created,
        dropped=dropped,
        rows_deleted=rows.rowcount,
        payloads_deleted=len(purged),
    )


async def _unlock(conn) -> None:
    """Release the advisory lock. If that fails, close the connection instead
    (ending its session releases the lock) rather than return it to the pool
    still holding the lock."""
    try:
        if conn.in_transaction():
            await conn.rollback()
        async with conn.begin():
            await conn.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": LOG_MAINTENANCE_LOCK}
            )
    except Exception as exc:
        _logger.warning("Log maintenance unlock failed: %s", type(exc).__name__)
        await conn.invalidate()


async def log_maintenance_loop(session_factory, settings: Settings) -> None:
    """Run now, then every 24 h; after a failed run, retry after 1 h. A failing
    run is logged (class only, no data) and the loop goes on; a run skipped
    because another runner holds the lock counts as a success. Cancellation
    propagates."""
    while True:
        try:
            await run_log_maintenance(session_factory, settings, datetime.now(timezone.utc))
            delay = _INTERVAL_SECONDS
        except Exception as exc:
            _logger.error("Log maintenance failed: %s", type(exc).__name__)
            delay = _RETRY_SECONDS
        await asyncio.sleep(delay)
