from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select, text

from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel
from adapters.sqlalchemy.partitions import ensure_partitions, list_partitions, partition_name
from main import app


@pytest.fixture
async def session(client):
    async with app.state.session_factory() as session:
        yield session


async def _make_instance_id(session) -> int:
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


async def test_partitions_exist_for_now(session):
    today = datetime.now(timezone.utc).date()
    names = [name for name, _ in await list_partitions(session)]
    assert partition_name(today) in names
    assert (today.replace(day=1)) in [month for _, month in await list_partitions(session)]


async def test_ensure_partitions_is_idempotent(session):
    # Four years ahead: far from any month the migration or conftest creates
    # (they cover one month back to two ahead of today), whatever today is.
    year = datetime.now(timezone.utc).year + 4
    expected = [f"call_logs_{year}_01", f"call_logs_{year}_02", f"call_logs_{year}_03"]
    try:
        assert await ensure_partitions(session, date(year, 1, 1), date(year, 3, 1)) == expected
        assert await ensure_partitions(session, date(year, 1, 1), date(year, 3, 1)) == []

        instance_id = await _make_instance_id(session)
        session.add(_log(instance_id, datetime(year, 2, 10, 12, tzinfo=timezone.utc)))
        await session.flush()
        in_partition = await session.scalar(text(f"SELECT count(*) FROM call_logs_{year}_02"))
        assert in_partition == 1
    finally:
        await session.rollback()
        # The test DB persists across sessions: leave it as found.
        for name in expected:
            await session.execute(text(f"DROP TABLE IF EXISTS {name}"))
        await session.commit()


async def test_search_text_generated(session):
    instance_id = await _make_instance_id(session)
    log = _log(
        instance_id,
        datetime.now(timezone.utc),
        error_message="Bad Value",
    )
    session.add(log)
    await session.commit()
    search_text = await session.scalar(select(CallLogModel.search_text))
    assert "res.partner write shop" in search_text
    assert "bad value" in search_text


async def test_payload_encrypted_at_rest(session):
    session.add(
        CallLogPayloadModel(
            log_id=1,
            created_at=datetime.now(timezone.utc),
            request_body='{"a": 1}',
            response_body="x" * 5000,
            request_truncated=False,
            response_truncated=True,
        )
    )
    await session.commit()
    payload = await session.scalar(select(CallLogPayloadModel))
    assert payload.request_body == '{"a": 1}'
    assert payload.response_body == "x" * 5000
    raw = await session.scalar(text("SELECT request_body FROM call_log_payloads"))
    assert raw != '{"a": 1}'


async def test_app_debug_until_null_by_default(client, make_user, make_instance, make_app):
    owner = await make_user("owner")
    instance = await make_instance(owner)
    created = await make_app(owner, instance["id"])
    r = await client.get(f"/instances/{instance['id']}/apps/{created['id']}", headers=owner.headers)
    assert r.status_code == 200, r.text
    assert r.json()["debug_until"] is None
