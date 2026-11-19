"""Test harness: the real app (lifespan included) on a dedicated test database.

The test database is `<APP_DB_NAME>_test` on the same Postgres server as the dev
database (same credentials, from .env). It is created if missing and migrated
to head once per session; every test starts with empty tables.
"""

import os

# Must run before the app reads its settings (Settings() is built in lifespan).
os.environ["APP_ENV"] = "dev"  # skip /run/secrets
os.environ["APP_LOGIN_RESPONSE_TIME_MS"] = "0"  # no constant-time login delay

from config.settings import Settings  # noqa: E402

os.environ["APP_DB_NAME"] = f"{Settings().db_name}_test"

from collections.abc import AsyncIterator, Awaitable, Callable  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from datetime import date, datetime, timezone  # noqa: E402
from typing import Any  # noqa: E402

import httpx  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402
from psycopg import sql  # noqa: E402
from sqlalchemy import text  # noqa: E402

import cli  # noqa: E402
from adapters.odoo import get_odoo_client_factory  # noqa: E402
from adapters.sqlalchemy.database import make_engine  # noqa: E402
from adapters.sqlalchemy.partitions import ensure_partitions  # noqa: E402
from domain.errors import OdooError  # noqa: E402
from domain.instance import Instance  # noqa: E402
from domain.odoo import OdooModelInfo  # noqa: E402
from main import app  # noqa: E402

# Every table holding test data. Kept explicit: a new table must be added here.
TABLES = [
    "users",
    "user_sessions",
    "user_identities",
    "sso_states",
    "instances",
    "instance_users",
    "instance_models",
    "apps",
    "app_users",
    "api_keys",
    "api_key_permissions",
    "call_logs",
    "call_log_payloads",
]


@dataclass
class AuthUser:
    id: int
    username: str
    email: str
    headers: dict[str, str]


def _ensure_test_database(settings: Settings) -> None:
    with psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password.get_secret_value(),
        dbname="postgres",
        sslmode=settings.db_sslmode,
        autocommit=True,
    ) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (settings.db_name,)
        ).fetchone()
        if not exists:
            conn.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(settings.db_name))
            )


@pytest.fixture(scope="session")
def test_database() -> None:
    _ensure_test_database(Settings())
    cli._run_migrations()


class FakeOdoo:
    """An OdooClientFactory that is also the OdooClient: no network in API tests."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.models: list[OdooModelInfo] = []
        self.error: OdooError | None = None
        self.list_calls = 0
        self.instances: list[Instance] = []
        self.call_result: Any = None
        self.call_error: OdooError | None = None
        self.calls: list[tuple] = []

    def for_instance(self, instance: Instance) -> "FakeOdoo":
        self.instances.append(instance)
        return self

    async def list_models(self) -> list[OdooModelInfo]:
        self.list_calls += 1
        if self.error is not None:
            raise self.error
        return list(self.models)

    async def call(self, model, method, ids, params, context):
        self.calls.append((model, method, ids, params, context))
        if self.call_error is not None:
            raise self.call_error
        return self.call_result


_fake_odoo = FakeOdoo()


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def _ensure_test_partitions() -> None:
    """The test DB is migrated once and then reused: make sure the previous
    month, the current one and the next two have a call_logs partition,
    whenever it was first migrated (tests insert rows up to a few days back).

    Runs before the lifespan starts, so it never races the startup log
    maintenance (which would only drop partitions older than the retention).
    """
    today = datetime.now(timezone.utc).date()
    engine = make_engine(Settings())
    try:
        async with engine.begin() as conn:
            await ensure_partitions(
                conn, _add_months(today, -1), _add_months(today, 2)
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
async def client(test_database) -> AsyncIterator[httpx.AsyncClient]:
    app.dependency_overrides[get_odoo_client_factory] = lambda: _fake_odoo
    await _ensure_test_partitions()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    app.dependency_overrides.pop(get_odoo_client_factory, None)


@pytest.fixture(autouse=True)
async def empty_tables(client) -> None:
    # Before (not after) each test: a crashed run cannot leak data into the next.
    _fake_odoo.reset()
    async with app.state.session_factory() as session:
        await session.execute(
            text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        )
        await session.commit()


@pytest.fixture
def make_user(client) -> Callable[..., Awaitable[AuthUser]]:
    async def _make(username: str, email: str | None = None) -> AuthUser:
        email = email or f"{username}@test.io"
        r = await client.post(
            "/auth/signup", json={"username": username, "password": "pw", "email": email}
        )
        assert r.status_code == 201, r.text
        user = r.json()
        r = await client.post("/auth/login", json={"username": username, "password": "pw"})
        assert r.status_code == 200, r.text
        token = r.json()["access_token"]
        return AuthUser(
            id=user["id"],
            username=username,
            email=email,
            headers={"Authorization": f"Bearer {token}"},
        )

    return _make


@pytest.fixture
def make_instance(client) -> Callable[..., Awaitable[dict]]:
    async def _make(owner: AuthUser, name: str = "inst", **overrides) -> dict:
        r = await client.post(
            "/instances",
            headers=owner.headers,
            json={
                "name": name,
                "odoo_db": "db",
                "url": "https://odoo.test",
                "api_type": "json-2",
                "api_key": "k",
                **overrides,
            },
        )
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def make_app(client) -> Callable[..., Awaitable[dict]]:
    async def _make(owner: AuthUser, instance_id: int, name: str = "app") -> dict:
        r = await client.post(
            f"/instances/{instance_id}/apps", headers=owner.headers, json={"name": name}
        )
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture
def fake_odoo() -> FakeOdoo:
    return _fake_odoo
