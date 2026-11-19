"""Monthly partitions of `call_logs` (PARTITION BY RANGE (created_at), UTC months)."""

from datetime import date, datetime, timezone

from sqlalchemy import text

PARENT_TABLE = "call_logs"


def _month_start(month: date) -> date:
    return date(month.year, month.month, 1)


def _next_month(month: date) -> date:
    return date(month.year + (month.month == 12), month.month % 12 + 1, 1)


def partition_name(month: date) -> str:
    """`call_logs_2026_11` for any date of November 2026."""
    return f"{PARENT_TABLE}_{month.year:04d}_{month.month:02d}"


def _utc_midnight(day: date) -> str:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc).isoformat()


async def ensure_partitions(conn, first_month: date, last_month: date) -> list[str]:
    """Create the missing monthly partitions from first_month to last_month
    (inclusive). Returns the names actually created, so a second call returns [].

    `conn` is an AsyncConnection or AsyncSession; the caller commits.
    """
    existing = {name for name, _ in await list_partitions(conn)}
    created: list[str] = []
    month = _month_start(first_month)
    last = _month_start(last_month)
    while month <= last:
        name = partition_name(month)
        if name not in existing:
            # Identifiers and bounds are built from ints/dates only, never user input.
            await conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS {name} PARTITION OF {PARENT_TABLE} "
                    f"FOR VALUES FROM ('{_utc_midnight(month)}') "
                    f"TO ('{_utc_midnight(_next_month(month))}')"
                )
            )
            created.append(name)
        month = _next_month(month)
    return created


async def list_partitions(conn) -> list[tuple[str, date]]:
    """(partition name, first day of its month) for every call_logs partition,
    oldest first. Month taken from the name, which ensure_partitions controls."""
    result = await conn.execute(
        text(
            "SELECT c.relname FROM pg_inherits i "
            "JOIN pg_class c ON c.oid = i.inhrelid "
            "JOIN pg_class p ON p.oid = i.inhparent "
            "WHERE p.relname = :parent AND p.relnamespace = current_schema()::regnamespace "
            "ORDER BY c.relname"
        ),
        {"parent": PARENT_TABLE},
    )
    partitions = []
    for (name,) in result:
        year, month = name.removeprefix(f"{PARENT_TABLE}_").split("_")
        partitions.append((name, date(int(year), int(month), 1)))
    return partitions


async def drop_partition(conn, month: date) -> str:
    """Drop the partition of `month` (name built from a date only). Returns its name."""
    name = partition_name(month)
    await conn.execute(text(f"DROP TABLE IF EXISTS {name}"))
    return name


def next_month_start(month: date) -> date:
    """First day of the month after `month` (the exclusive upper bound of its partition)."""
    return _next_month(month)
