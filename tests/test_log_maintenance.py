from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text

from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel
from adapters.sqlalchemy.partitions import ensure_partitions, list_partitions
from config.settings import Settings
from main import app
from services.log_maintenance import LOG_MAINTENANCE_LOCK, run_log_maintenance

UTC = timezone.utc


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
    now = datetime(2027, 5, 15, 3, 0, tzinfo=UTC)
    result = await run_log_maintenance(app.state.session_factory, Settings(), now)
    assert not result.skipped
    async with app.state.session_factory() as session:
        names = {name for name, _ in await list_partitions(session)}
    assert {"call_logs_2027_05", "call_logs_2027_06", "call_logs_2027_07"} <= names
    assert {"call_logs_2027_05", "call_logs_2027_06", "call_logs_2027_07"} <= set(
        result.created
    )


async def test_retention_is_exact_to_the_day(session):
    # limit = 2026-11-16 12:00; partition 2026_10 is fully expired, 2026_11 straddles it.
    now = datetime(2027, 5, 15, 12, 0, tzinfo=UTC)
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
    assert "call_logs_2026_10" in result.dropped
    assert "call_logs_2026_11" not in result.dropped
    assert result.rows_deleted == 1
    async with app.state.session_factory() as check:
        remaining = set(await check.scalars(select(CallLogModel.app_name)))
    assert remaining == {"179d", "now"}


async def test_payloads_purged_after_7_days(session):
    now = datetime(2027, 5, 15, 12, 0, tzinfo=UTC)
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


async def test_second_runner_skips(session):
    got = await session.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOG_MAINTENANCE_LOCK})
    assert got is True
    try:
        result = await run_log_maintenance(
            app.state.session_factory, Settings(), datetime(2027, 5, 15, tzinfo=UTC)
        )
    finally:
        await session.rollback()
    assert result.skipped is True
    assert result.created == [] and result.dropped == []
