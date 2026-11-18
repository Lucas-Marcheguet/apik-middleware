import asyncio
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel
from adapters.sqlalchemy.partitions import (
    ensure_partitions,
    list_partitions,
    partition_name,
)
from config.settings import Settings
from main import app
from services import log_maintenance
from services.log_maintenance import (
    LOG_MAINTENANCE_LOCK,
    log_maintenance_loop,
    run_log_maintenance,
)

UTC = timezone.utc

# A fixed day of the year, five years in the past: far from the conftest window
# (one month back to two ahead of today) whatever the real date, so a run never
# creates or drops one of its partitions. Partitions a test creates there are
# dropped by `drop_new_partitions`, or by the next startup maintenance.
NOW = datetime(datetime.now(UTC).year - 5, 5, 15, 12, 0, tzinfo=UTC)


def _months_ahead(now: datetime, months: int) -> datetime:
    index = now.year * 12 + now.month - 1 + months
    return now.replace(year=index // 12, month=index % 12 + 1, day=1)


def _engine():
    return app.state.session_factory.kw["bind"]


async def _lock_is_free() -> bool:
    """Whether another connection can take the maintenance lock right now."""
    async with _engine().connect() as conn:
        got = await conn.scalar(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": LOG_MAINTENANCE_LOCK}
        )
        if got:
            await conn.execute(
                text("SELECT pg_advisory_unlock(:k)"), {"k": LOG_MAINTENANCE_LOCK}
            )
        await conn.commit()
    return bool(got)


@pytest.fixture
async def session(client):
    async with app.state.session_factory() as session:
        yield session


@pytest.fixture(autouse=True)
async def drop_new_partitions(client):
    """The test DB persists: drop every partition a test created, nothing else.

    Partitions that existed before the test (the conftest window) are kept.
    """
    async with app.state.session_factory() as session:
        before = {name for name, _ in await list_partitions(session)}
    yield
    async with app.state.session_factory() as session:
        for name, _ in await list_partitions(session):
            if name not in before:
                await session.execute(text(f"DROP TABLE IF EXISTS {name}"))
        await session.commit()


async def _instance_id(session) -> int:
    row = await session.execute(
        text(
            "INSERT INTO instances (name, odoo_db, url, api_type, api_key) "
            "VALUES ('i', 'db', 'https://odoo.test', 'json-2', 'k') RETURNING id"
        )
    )
    return row.scalar_one()


def _log(instance_id: int, created_at: datetime, **overrides) -> CallLogModel:
    values = dict(
        created_at=created_at,
        instance_id=instance_id,
        app_id=1,
        api_key_id=1,
        app_name="Shop",
        key_prefix="abcd",
        model="res.partner",
        method="write",
        status=200,
        duration_ms=12,
        request_bytes=10,
        response_bytes=20,
    )
    return CallLogModel(**{**values, **overrides})


async def _ensure_months(session, *days: datetime) -> None:
    for day in days:
        await ensure_partitions(session, day.date(), day.date())
    await session.commit()


async def test_creates_partitions_ahead():
    expected = {partition_name(_months_ahead(NOW, n)) for n in range(3)}
    async with app.state.session_factory() as session:
        before = {name for name, _ in await list_partitions(session)}
    assert not expected & before  # the run really has something to create

    result = await run_log_maintenance(app.state.session_factory, Settings(), NOW)

    assert not result.skipped
    async with app.state.session_factory() as session:
        names = {name for name, _ in await list_partitions(session)}
    assert expected <= names
    assert expected <= set(result.created)
    assert await _lock_is_free()


async def test_retention_is_exact_to_the_day(session):
    # limit = November 16 (or 17) 12:00 of the year before NOW: the October
    # partition is fully expired, the November one straddles the limit.
    now = NOW
    stamps = {
        "200d": now - timedelta(days=200),
        "181d": now - timedelta(days=181),
        "179d": now - timedelta(days=179),
        "now": now,
    }
    await _ensure_months(session, *stamps.values())
    instance_id = await _instance_id(session)
    for label, created_at in stamps.items():
        session.add(_log(instance_id, created_at, app_name=label))
    await session.commit()

    result = await run_log_maintenance(app.state.session_factory, Settings(), now)

    assert not result.skipped
    assert partition_name(stamps["200d"]) in result.dropped
    assert partition_name(stamps["181d"]) not in result.dropped
    assert result.rows_deleted == 1
    async with app.state.session_factory() as check:
        remaining = set(await check.scalars(select(CallLogModel.app_name)))
    assert remaining == {"179d", "now"}


async def test_payloads_purged_after_7_days(session):
    now = NOW
    old, recent = now - timedelta(days=8), now - timedelta(days=6)
    await _ensure_months(session, old, recent)
    instance_id = await _instance_id(session)
    old_log = _log(instance_id, old, has_payload=True)
    recent_log = _log(instance_id, recent, has_payload=True)
    session.add_all([old_log, recent_log])
    await session.flush()
    session.add_all(
        [
            CallLogPayloadModel(log_id=old_log.id, created_at=old, request_body="a"),
            CallLogPayloadModel(log_id=recent_log.id, created_at=recent, request_body="b"),
        ]
    )
    await session.commit()
    old_id, recent_id = old_log.id, recent_log.id

    result = await run_log_maintenance(app.state.session_factory, Settings(), now)

    assert result.payloads_deleted == 1
    async with app.state.session_factory() as check:
        assert set(await check.scalars(select(CallLogPayloadModel.log_id))) == {recent_id}
        flags = dict(
            (await check.execute(select(CallLogModel.id, CallLogModel.has_payload))).all()
        )
    assert flags == {old_id: False, recent_id: True}


async def test_second_runner_skips():
    # Another runner holds the session-level lock on its own connection.
    async with _engine().connect() as other:
        got = await other.scalar(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": LOG_MAINTENANCE_LOCK}
        )
        await other.commit()
        assert got is True
        try:
            result = await run_log_maintenance(app.state.session_factory, Settings(), NOW)
        finally:
            await other.execute(
                text("SELECT pg_advisory_unlock(:k)"), {"k": LOG_MAINTENANCE_LOCK}
            )
            await other.commit()
    assert result.skipped is True
    assert result.created == [] and result.dropped == []
    async with app.state.session_factory() as session:
        names = {name for name, _ in await list_partitions(session)}
    assert partition_name(NOW) not in names  # it did nothing


async def test_lock_released_after_failed_run(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(log_maintenance, "ensure_partitions", boom)
    with pytest.raises(RuntimeError):
        await run_log_maintenance(app.state.session_factory, Settings(), NOW)
    assert await _lock_is_free()


async def test_ddl_lock_timeout_does_not_fail_the_run(session, monkeypatch, caplog):
    """A long reader (e.g. a CSV export) holds ACCESS SHARE on call_logs: the
    partition DDL gives up after the lock timeout, the rest of the run goes on."""
    monkeypatch.setattr(log_maintenance, "DDL_LOCK_TIMEOUT", "200ms")
    old, recent = NOW - timedelta(days=8), NOW - timedelta(days=6)
    await _ensure_months(session, old, recent)
    instance_id = await _instance_id(session)
    old_log = _log(instance_id, old, has_payload=True)
    recent_log = _log(instance_id, recent, has_payload=True)
    session.add_all([old_log, recent_log])
    await session.flush()
    session.add_all(
        [
            CallLogPayloadModel(log_id=old_log.id, created_at=old, request_body="a"),
            CallLogPayloadModel(log_id=recent_log.id, created_at=recent, request_body="b"),
        ]
    )
    await session.commit()
    old_id, recent_id = old_log.id, recent_log.id

    async with _engine().connect() as reader:
        await reader.execute(text("LOCK TABLE call_logs IN ACCESS SHARE MODE"))
        try:
            with caplog.at_level(logging.WARNING):
                result = await asyncio.wait_for(
                    run_log_maintenance(app.state.session_factory, Settings(), NOW), 30
                )
        finally:
            await reader.rollback()

    assert not result.skipped
    assert result.created == []
    assert result.payloads_deleted == 1
    assert "LockNotAvailable" in caplog.text
    async with app.state.session_factory() as check:
        names = {name for name, _ in await list_partitions(check)}
        assert set(await check.scalars(select(CallLogPayloadModel.log_id))) == {recent_id}
        flags = dict(
            (await check.execute(select(CallLogModel.id, CallLogModel.has_payload))).all()
        )
    assert partition_name(_months_ahead(NOW, 1)) not in names  # retried next run
    assert flags == {old_id: False, recent_id: True}
    assert await _lock_is_free()


async def test_loop_retries_after_an_hour_on_failure(monkeypatch):
    outcomes = [RuntimeError("boom"), log_maintenance.MaintenanceResult(),
                log_maintenance.MaintenanceResult(skipped=True)]
    delays: list[float] = []

    async def fake_run(session_factory, settings, now):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def fake_sleep(seconds):
        delays.append(seconds)
        if not outcomes:
            raise asyncio.CancelledError

    monkeypatch.setattr(log_maintenance, "run_log_maintenance", fake_run)
    monkeypatch.setattr(log_maintenance, "asyncio", SimpleNamespace(sleep=fake_sleep))
    with pytest.raises(asyncio.CancelledError):
        await log_maintenance_loop(None, Settings())
    # Failure: retry after 1 h. Success or skipped (another runner): 24 h.
    assert delays == [3600, 24 * 3600, 24 * 3600]
