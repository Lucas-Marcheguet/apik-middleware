"""Call recording: every /json/2 call with a valid key lands in call_logs, and
bodies in call_log_payloads only during the app's debug window."""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import main
from domain.call_log import PAYLOAD_MAX_BYTES, truncate_body
from routes.apps import json2
from adapters.sqlalchemy.call_log import SqlCallLogRepository
from domain.errors import OdooCallError
from domain.odoo import OdooModelInfo

P = OdooModelInfo("res.partner", "Contact")
APP_UUID = uuid.uuid4()


class World:
    def __init__(self, app_uuid, inst_id, app_id, key_id, key_prefix, raw_key, headers):
        self.app_uuid = app_uuid
        self.inst_id, self.app_id, self.key_id = inst_id, app_id, key_id
        self.key_prefix, self.raw_key, self.headers = key_prefix, raw_key, headers

    def url(self, path: str) -> str:
        return f"/app/{self.app_uuid}/json/2/{path}"

    @property
    def key(self) -> dict:
        return {"X-API-Key": self.raw_key}


@pytest.fixture
async def world(client, make_user, make_instance, make_app, fake_odoo) -> World:
    alice = await make_user("alice")
    fake_odoo.models = [P]
    inst = await make_instance(alice)
    base = f"/instances/{inst['id']}"
    r = await client.get(f"{base}/models", headers=alice.headers)
    model_id = r.json()[0]["id"]
    r = await client.patch(
        f"{base}/models/allowed",
        json={"model_ids": [model_id], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    app = await make_app(alice, inst["id"], "a1")
    r = await client.post(f"{base}/apps/{app['id']}/api-keys", headers=alice.headers)
    assert r.status_code == 201, r.text
    key = r.json()
    # Read right only: a write call is a refusal.
    r = await client.put(
        f"{base}/apps/{app['id']}/api-keys/{key['id']}/permissions",
        json=[{"model_id": model_id, "rights": ["read"]}],
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    return World(
        app["uuid"], inst["id"], app["id"], key["id"], key["prefix"], key["key"], alice.headers
    )


async def _rows(sql: str = "SELECT * FROM call_logs ORDER BY id") -> list[dict]:
    async with main.app.state.session_factory() as session:
        result = await session.execute(text(sql))
        return [dict(row) for row in result.mappings()]


async def _set_debug_until(world, value: datetime) -> None:
    async with main.app.state.session_factory() as session:
        await session.execute(
            text("UPDATE apps SET debug_until = :v WHERE id = :a"),
            {"v": value, "a": world.app_id},
        )
        await session.commit()


async def _payload(log_id: int):
    """The decrypted bodies, read through the ORM (the columns are encrypted)."""
    from adapters.sqlalchemy.models.call_log import CallLogPayloadModel

    async with main.app.state.session_factory() as session:
        return await session.get(CallLogPayloadModel, log_id)


async def test_success_logged(client, world, fake_odoo):
    fake_odoo.call_result = [{"id": 1}]
    body = json.dumps({"fields": ["name"], "domain": [], "context": {"lang": "fr"}})
    r = await client.post(
        world.url("res.partner/search_read"), content=body, headers=world.key
    )
    assert r.status_code == 200, r.text
    (row,) = await _rows()
    assert row["status"] == 200
    assert (row["model"], row["method"]) == ("res.partner", "search_read")
    assert row["param_names"] == ["domain", "fields"]
    assert row["ids_count"] is None
    assert row["request_bytes"] == len(body)
    assert row["response_bytes"] == len(r.content)
    assert row["has_payload"] is False
    assert row["app_name"] == "a1"
    assert row["key_prefix"] == world.key_prefix
    assert (row["instance_id"], row["app_id"], row["api_key_id"]) == (
        world.inst_id,
        world.app_id,
        world.key_id,
    )
    assert row["error_name"] is None and row["error_message"] is None
    assert row["duration_ms"] >= 0
    assert abs(datetime.now(timezone.utc) - row["created_at"]) < timedelta(minutes=1)
    assert await _rows("SELECT * FROM call_log_payloads") == []


async def test_refusals_logged(client, world):
    r = await client.post(world.url("res.partner/write"), json={}, headers=world.key)
    assert r.status_code == 403
    r = await client.post(
        world.url("res.partner/read"), json={"ids": [True]}, headers=world.key
    )
    assert r.status_code == 422
    first, second = await _rows()
    assert (first["status"], second["status"]) == (403, 422)
    assert first["error_name"] == "apik_middleware.AccessDenied"
    assert second["error_name"] == "apik_middleware.ValidationError"
    assert second["ids_count"] is None


async def test_ids_count_and_param_names(client, world):
    r = await client.post(
        world.url("res.partner/read"),
        json={"ids": [1, 2, 3], "fields": ["name"]},
        headers=world.key,
    )
    assert r.status_code == 200, r.text
    (row,) = await _rows()
    assert row["ids_count"] == 3
    assert row["param_names"] == ["fields"]


async def test_invalid_json_logged_without_shape(client, world):
    r = await client.post(
        world.url("res.partner/read"),
        content=b"not json",
        headers={**world.key, "Content-Type": "application/json"},
    )
    assert r.status_code == 422
    (row,) = await _rows()
    assert row["status"] == 422
    assert row["ids_count"] is None and row["param_names"] is None
    assert row["request_bytes"] == len(b"not json")


async def test_disabled_app_logged(client, world):
    r = await client.patch(
        f"/instances/{world.inst_id}/apps/{world.app_id}",
        json={"is_active": False},
        headers=world.headers,
    )
    assert r.status_code == 200, r.text
    r = await client.post(world.url("res.partner/read"), json={}, headers=world.key)
    assert r.status_code == 403
    (row,) = await _rows()
    assert row["status"] == 403
    assert row["error_name"] == "apik_middleware.AppDisabled"


async def test_invalid_key_not_logged(client, world):
    r = await client.post(world.url("res.partner/read"), json={})
    assert r.status_code == 401
    r = await client.post(
        world.url("res.partner/read"), json={}, headers={"X-API-Key": "nope"}
    )
    assert r.status_code == 401
    assert await _rows() == []


async def test_odoo_error_logged(client, world, fake_odoo):
    fake_odoo.call_error = OdooCallError(
        422, "odoo.exceptions.ValidationError", "x" * 800
    )
    r = await client.post(world.url("res.partner/read"), json={}, headers=world.key)
    assert r.status_code == 422
    (row,) = await _rows()
    assert row["error_name"] == "odoo.exceptions.ValidationError"
    assert len(row["error_message"]) == 500
    assert row["response_bytes"] == len(r.content)


async def test_unexpected_exception_logged_as_500(client, world, fake_odoo):
    fake_odoo.call_error = RuntimeError("secret boom")
    r = await client.post(world.url("res.partner/read"), json={}, headers=world.key)
    assert r.status_code == 500
    assert r.json()["name"] == "apik_middleware.InternalError"
    (row,) = await _rows()
    assert row["status"] == 500
    assert row["error_name"] == "apik_middleware.InternalError"
    assert row["error_message"] is None


async def test_debug_payload_window(client, world, fake_odoo):
    fake_odoo.call_result = [{"id": 7}]
    body = json.dumps({"domain": [["name", "=", "Zoé"]]})
    await _set_debug_until(world, datetime.now(timezone.utc) + timedelta(hours=1))
    r = await client.post(
        world.url("res.partner/search_read"), content=body, headers=world.key
    )
    assert r.status_code == 200, r.text
    (row,) = await _rows()
    assert row["has_payload"] is True
    payload = await _payload(row["id"])
    assert payload.request_body == body
    assert payload.response_body == r.text
    assert (payload.request_truncated, payload.response_truncated) == (False, False)
    # Stored encrypted: the clear text is not in the table.
    (raw,) = await _rows("SELECT request_body FROM call_log_payloads")
    assert raw["request_body"] != body and "domain" not in raw["request_body"]

    await _set_debug_until(world, datetime.now(timezone.utc) - timedelta(seconds=1))
    await client.post(world.url("res.partner/search_read"), content=body, headers=world.key)
    _, expired = await _rows()
    assert expired["has_payload"] is False
    assert len(await _rows("SELECT * FROM call_log_payloads")) == 1


async def test_large_body_truncated(client, world, fake_odoo):
    await _set_debug_until(world, datetime.now(timezone.utc) + timedelta(hours=1))
    body = json.dumps({"domain": "a" * 1_500_000})
    r = await client.post(world.url("res.partner/read"), content=body, headers=world.key)
    assert r.status_code == 200, r.text
    (row,) = await _rows()
    assert row["request_bytes"] == len(body)
    payload = await _payload(row["id"])
    assert payload.request_truncated is True
    assert len(payload.request_body.encode()) <= 1024 * 1024
    assert payload.response_truncated is False


async def test_log_failure_does_not_change_response(
    client, world, fake_odoo, monkeypatch, caplog
):
    fake_odoo.call_result = [{"id": 1, "name": "TopSecretName"}]

    async def boom(self, record, payload):
        raise RuntimeError("TopSecretName in message")

    monkeypatch.setattr(SqlCallLogRepository, "add", boom)
    await _set_debug_until(world, datetime.now(timezone.utc) + timedelta(hours=1))
    with caplog.at_level(logging.WARNING):
        r = await client.post(
            world.url("res.partner/read"), json={"fields": ["TopSecretName"]}, headers=world.key
        )
    assert r.status_code == 200
    assert r.json() == [{"id": 1, "name": "TopSecretName"}]
    warnings = [x for x in caplog.records if "call log write failed" in x.getMessage()]
    assert len(warnings) == 1
    assert "RuntimeError" in warnings[0].getMessage()
    assert "TopSecretName" not in caplog.text
    assert await _rows() == []


async def test_cancellation_propagates_unchanged():
    """Called directly: the HTTP stack would turn a cancellation into its own
    error, and the point is what the route itself raises."""
    from types import SimpleNamespace

    from fastapi import BackgroundTasks

    class Request:
        headers = {"X-API-Key": "k"}

        async def stream(self):
            yield b"{}"

    class Auth:
        async def resolve(self, raw_key):
            return SimpleNamespace(
                app=SimpleNamespace(is_active=True, uuid=APP_UUID)
            )

    class Gateway:
        async def call(self, *args):
            raise asyncio.CancelledError

    class Recorder:
        recorded = False

        async def record(self, record, payload):
            self.recorded = True

    recorder, background = Recorder(), BackgroundTasks()
    with pytest.raises(asyncio.CancelledError):
        await json2.call_odoo(
            str(APP_UUID), "res.partner", "read", Request(), background, Auth(), Gateway(), recorder,
            SimpleNamespace(json2_max_request_bytes=100),
        )
    assert not recorder.recorded and not background.tasks


async def test_record_preparation_failure_does_not_change_response(
    client, world, fake_odoo, monkeypatch, caplog
):
    fake_odoo.call_result = [{"name": "TopSecretName"}]

    def boom(*args, **kwargs):
        raise ValueError("TopSecretName")

    monkeypatch.setattr(json2, "_build_record", boom)
    with caplog.at_level(logging.WARNING):
        r = await client.post(world.url("res.partner/read"), json={}, headers=world.key)
    assert r.status_code == 200
    assert r.json() == [{"name": "TopSecretName"}]
    assert "ValueError" in caplog.text
    assert "TopSecretName" not in caplog.text
    assert await _rows() == []


@pytest.mark.parametrize(
    "raw,flag",
    [
        (b"a" * (PAYLOAD_MAX_BYTES - 1) + "é".encode(), True),
        (b"\xff" * PAYLOAD_MAX_BYTES, True),
        (b"a" * (PAYLOAD_MAX_BYTES + 5), True),
        (b"hello", False),
    ],
)
def test_truncate_body_caps_encoded_size(raw, flag):
    text, truncated = truncate_body(raw)
    assert len(text.encode()) <= PAYLOAD_MAX_BYTES
    assert truncated is flag
