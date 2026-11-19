import logging

import pytest

from adapters.sqlalchemy.database import get_session
from main import app


async def test_health_is_public_and_minimal(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_health_does_not_touch_the_database(client):
    async def boom():
        raise RuntimeError("db must not be used")
        yield

    app.dependency_overrides[get_session] = boom
    try:
        assert (await client.get("/health")).status_code == 200
    finally:
        app.dependency_overrides.pop(get_session, None)


async def test_ready_ok(client):
    r = await client.get("/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


async def test_ready_unavailable_on_db_failure(client):
    class BrokenSession:
        async def execute(self, *args, **kwargs):
            raise ConnectionError("secret-host:5432 refused")

    async def broken():
        yield BrokenSession()

    app.dependency_overrides[get_session] = broken
    try:
        r = await client.get("/health/ready")
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert r.status_code == 503
    assert r.json() == {"status": "unavailable"}


async def test_health_probes_log_at_debug(client, caplog):
    with caplog.at_level(logging.DEBUG, logger="main"):
        await client.get("/health")
        await client.get("/health/ready")
    records = [r for r in caplog.records if "/health" in r.getMessage()]
    assert records and all(r.levelno == logging.DEBUG for r in records)
