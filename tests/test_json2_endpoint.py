"""The JSON-2 endpoint: relay, body rules and the JSON-2 error shapes."""

import logging
from datetime import datetime

import pytest
from sqlalchemy import text

import main
from domain.errors import (
    InstanceMisconfigured,
    OdooAuthFailed,
    OdooCallError,
    OdooTimeout,
    OdooUnreachable,
)
from domain.odoo import OdooModelInfo
from services import get_settings

P = OdooModelInfo("res.partner", "Contact")
KEYS = {"name", "message", "arguments", "context"}


class World:
    def __init__(self, app_uuid, inst_id, app_id, key_id, raw_key, headers):
        self.app_uuid = app_uuid
        self.inst_id, self.app_id, self.key_id = inst_id, app_id, key_id
        self.raw_key, self.headers = raw_key, headers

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
    r = await client.put(
        f"{base}/apps/{app['id']}/api-keys/{key['id']}/permissions",
        json=[{"model_id": model_id, "rights": ["read", "write"]}],
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    return World(app["uuid"], inst["id"], app["id"], key["id"], key["key"], alice.headers)


async def test_success_relays_result(client, world, fake_odoo):
    fake_odoo.call_result = [{"id": 1, "name": "A"}]
    r = await client.post(
        world.url("res.partner/search_read"),
        json={"domain": [], "fields": ["name"]},
        headers=world.key,
    )
    assert r.status_code == 200, r.text
    assert r.json() == [{"id": 1, "name": "A"}]


async def test_ids_and_context_split(client, world, fake_odoo):
    r = await client.post(
        world.url("res.partner/read"),
        json={"ids": [1, 2], "context": {"lang": "fr_FR"}, "fields": ["name"]},
        headers=world.key,
    )
    assert r.status_code == 200, r.text
    assert fake_odoo.calls[-1] == (
        "res.partner",
        "read",
        [1, 2],
        {"fields": ["name"]},
        {"lang": "fr_FR"},
    )


async def test_empty_body_is_an_empty_object(client, world, fake_odoo):
    r = await client.post(world.url("res.partner/search"), headers=world.key)
    assert r.status_code == 200, r.text
    assert fake_odoo.calls[-1] == ("res.partner", "search", None, {}, None)


@pytest.mark.parametrize(
    "raw",
    [
        b"[1]",
        b"not json",
        b'{"ids": [true, 1]}',
        b'{"ids": "1"}',
        b'{"ids": [1.5]}',
        b'{"ids": [null]}',
        b'{"context": []}',
    ],
)
async def test_bad_bodies(client, world, fake_odoo, raw):
    r = await client.post(
        world.url("res.partner/read"),
        content=raw,
        headers={**world.key, "Content-Type": "application/json"},
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert set(body) == KEYS
    assert body["name"] == "apik_middleware.ValidationError"
    assert fake_odoo.calls == []


@pytest.mark.parametrize(
    "path",
    ["RES.PARTNER/search_read", "res.partner.x/search_read", "res.partner/__init__"],
)
async def test_unknown_names_refused(client, world, fake_odoo, path):
    r = await client.post(world.url(path), json={}, headers=world.key)
    assert r.status_code == 403, r.text
    assert r.json()["name"] == "apik_middleware.AccessDenied"
    assert fake_odoo.calls == []


async def _revoke(world) -> None:
    async with main.app.state.session_factory() as session:
        await session.execute(
            text("UPDATE api_keys SET revoked_at = now() WHERE id = :k"),
            {"k": world.key_id},
        )
        await session.commit()


async def _disable(client, world) -> None:
    r = await client.patch(
        f"/instances/{world.inst_id}/apps/{world.app_id}",
        json={"is_active": False},
        headers=world.headers,
    )
    assert r.status_code == 200, r.text


ODOO_ERRORS = [
    (OdooCallError(404, "odoo.exceptions.MissingError", "Record does not exist"),
     404, "odoo.exceptions.MissingError"),
    (OdooUnreachable(), 502, "apik_middleware.OdooUnreachable"),
    (OdooTimeout(), 504, "apik_middleware.OdooTimeout"),
    (InstanceMisconfigured(), 502, "apik_middleware.InstanceMisconfigured"),
    (OdooAuthFailed(), 502, "apik_middleware.InstanceAuthFailed"),
]


@pytest.mark.parametrize(
    "case", ["missing_header", "bad_key", "revoked", "disabled", "denied", "bad_body"]
)
async def test_error_shapes_before_odoo(client, world, fake_odoo, case):
    headers, path, content = world.key, "res.partner/read", b"{}"
    status, name = {
        "missing_header": (401, "apik_middleware.InvalidApiKey"),
        "bad_key": (401, "apik_middleware.InvalidApiKey"),
        "revoked": (401, "apik_middleware.InvalidApiKey"),
        "disabled": (403, "apik_middleware.AppDisabled"),
        "denied": (403, "apik_middleware.AccessDenied"),
        "bad_body": (422, "apik_middleware.ValidationError"),
    }[case]
    if case == "missing_header":
        headers = {}
    elif case == "bad_key":
        headers = {"X-API-Key": "nope"}
    elif case == "revoked":
        await _revoke(world)
    elif case == "disabled":
        await _disable(client, world)
    elif case == "denied":
        path = "sale.order/read"
    elif case == "bad_body":
        content = b"[]"
    r = await client.post(world.url(path), content=content, headers=headers)
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == KEYS
    assert "detail" not in body
    assert body["name"] == name
    assert body["arguments"] == [body["message"]]
    assert body["context"] == {}
    assert fake_odoo.calls == []


@pytest.mark.parametrize("error,status,name", ODOO_ERRORS)
async def test_error_shapes_odoo(client, world, fake_odoo, error, status, name):
    fake_odoo.call_error = error
    r = await client.post(world.url("res.partner/read"), json={}, headers=world.key)
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == KEYS
    assert "detail" not in body
    assert body["name"] == name
    assert body["arguments"] == [body["message"]]
    assert body["context"] == {}


async def test_odoo_call_error_relays_arguments_and_context(client, world, fake_odoo):
    fake_odoo.call_error = OdooCallError(
        400, "odoo.exceptions.UserError", "Nope", ["Nope", 1], {"debug": "x"}
    )
    r = await client.post(world.url("res.partner/write"), json={}, headers=world.key)
    assert r.status_code == 400
    assert r.json() == {
        "name": "odoo.exceptions.UserError",
        "message": "Nope",
        "arguments": ["Nope", 1],
        "context": {"debug": "x"},
    }


async def test_non_json_native_result(client, world, fake_odoo):
    fake_odoo.call_result = {"when": datetime(2026, 11, 16, 12, 0), "raw": b"ab"}
    r = await client.post(world.url("res.partner/read"), json={}, headers=world.key)
    assert r.status_code == 200, r.text
    assert r.json()["when"] == "2026-11-16T12:00:00"


INTERNAL_ERROR = {
    "name": "apik_middleware.InternalError",
    "message": "Internal error",
    "arguments": ["Internal error"],
    "context": {},
}


async def test_unexpected_error_has_json2_shape(client, world, fake_odoo, caplog):
    fake_odoo.call_error = RuntimeError("boom")
    with caplog.at_level(logging.ERROR):
        r = await client.post(
            world.url("res.partner/read"), json={"fields": ["BodyValue"]}, headers=world.key
        )
    assert r.status_code == 500
    assert r.json() == INTERNAL_ERROR
    # Logged server-side with its traceback, never with the body or the key.
    errors = [x for x in caplog.records if x.levelno >= logging.ERROR and x.exc_info]
    assert len(errors) == 1 and errors[0].exc_info[0] is RuntimeError
    assert "BodyValue" not in caplog.text
    assert world.raw_key not in caplog.text


async def test_deeply_nested_body_is_a_validation_error(client, world, fake_odoo):
    depth = 1_000_000  # Python 3.14 decodes 100 000 levels; 1 000 000 overflows
    raw = b'{"domain": ' + b"[" * depth + b"]" * depth + b"}"
    r = await client.post(
        world.url("res.partner/read"),
        content=raw,
        headers={**world.key, "Content-Type": "application/json"},
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert set(body) == KEYS
    assert body["name"] == "apik_middleware.ValidationError"
    assert fake_odoo.calls == []


async def test_disabled_app_refused_before_body_checks(client, world, fake_odoo):
    await _disable(client, world)
    r = await client.post(
        world.url("res.partner/read"),
        content=b"not json",
        headers={**world.key, "Content-Type": "application/json"},
    )
    assert r.status_code == 403, r.text
    assert r.json()["name"] == "apik_middleware.AppDisabled"
    assert fake_odoo.calls == []


@pytest.fixture
def small_body_cap():
    settings = main.app.state.settings.model_copy(update={"json2_max_request_bytes": 100})
    main.app.dependency_overrides[get_settings] = lambda: settings
    yield 100
    main.app.dependency_overrides.pop(get_settings, None)


async def _chunks(*parts: bytes):
    for part in parts:
        yield part


@pytest.mark.parametrize("streamed", [False, True])
async def test_body_over_the_cap_is_refused(
    client, world, fake_odoo, small_body_cap, streamed
):
    raw = b'{"domain": "' + b"a" * 200 + b'"}'
    # Streamed: no Content-Length, the cap is enforced while reading.
    content = _chunks(raw[:60], raw[60:120], raw[120:]) if streamed else raw
    r = await client.post(
        world.url("res.partner/read"),
        content=content,
        headers={**world.key, "Content-Type": "application/json"},
    )
    assert r.status_code == 413, r.text
    assert r.json() == {
        "name": "apik_middleware.RequestTooLarge",
        "message": "Request body exceeds 100 bytes",
        "arguments": ["Request body exceeds 100 bytes"],
        "context": {},
    }
    assert fake_odoo.calls == []
    async with main.app.state.session_factory() as session:
        row = (await session.execute(text("SELECT * FROM call_logs"))).mappings().one()
    assert row["status"] == 413
    assert row["error_name"] == "apik_middleware.RequestTooLarge"
    assert row["request_bytes"] <= len(raw)


async def test_body_at_the_cap_is_accepted(client, world, fake_odoo, small_body_cap):
    raw = b'{"domain": "' + b"a" * (small_body_cap - 14) + b'"}'
    assert len(raw) == small_body_cap
    r = await client.post(
        world.url("res.partner/read"),
        content=_chunks(raw[:50], raw[50:]),
        headers={**world.key, "Content-Type": "application/json"},
    )
    assert r.status_code == 200, r.text
