"""The app's public UUID: exposed by the API, named in the JSON-2 URL, and the
key must belong to that app."""

import uuid

import pytest
from sqlalchemy import text

import main
from domain.odoo import OdooModelInfo

P = OdooModelInfo("res.partner", "Contact")
KEYS = {"name", "message", "arguments", "context"}


def call_url(app_uuid: str, path: str = "res.partner/search_read") -> str:
    return f"/app/{app_uuid}/json/2/{path}"


@pytest.fixture
async def world(client, make_user, make_instance, make_app, fake_odoo):
    """Two apps (a1 with key k1, a2 with key k2) on one instance, read right."""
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
    out = {"alice": alice, "inst": inst["id"]}
    for tag in ("a1", "a2"):
        app = await make_app(alice, inst["id"], tag)
        r = await client.post(f"{base}/apps/{app['id']}/api-keys", headers=alice.headers)
        assert r.status_code == 201, r.text
        key = r.json()
        r = await client.put(
            f"{base}/apps/{app['id']}/api-keys/{key['id']}/permissions",
            json=[{"model_id": model_id, "rights": ["read"]}],
            headers=alice.headers,
        )
        assert r.status_code == 200, r.text
        out[tag] = {"app": app, "key": {"X-API-Key": key["key"]}}
    return out


async def test_app_has_uuid(client, world):
    alice, inst = world["alice"], world["inst"]
    a1, a2 = world["a1"]["app"], world["a2"]["app"]
    assert uuid.UUID(a1["uuid"]).version == 4
    assert a1["uuid"] != a2["uuid"]
    r = await client.get(f"/instances/{inst}/apps/{a1['id']}", headers=alice.headers)
    assert r.json()["uuid"] == a1["uuid"]


async def test_uuid_is_not_an_input(client, world):
    alice, inst = world["alice"], world["inst"]
    a1 = world["a1"]["app"]
    r = await client.post(
        f"/instances/{inst}/apps",
        json={"name": "x", "uuid": str(uuid.uuid4())},
        headers=alice.headers,
    )
    assert r.status_code == 422
    r = await client.patch(
        f"/instances/{inst}/apps/{a1['id']}",
        json={"uuid": str(uuid.uuid4())},
        headers=alice.headers,
    )
    assert r.status_code == 422


async def test_uuid_route_success(client, world, fake_odoo):
    fake_odoo.call_result = [{"id": 1}]
    r = await client.post(
        call_url(world["a1"]["app"]["uuid"]), json={}, headers=world["a1"]["key"]
    )
    assert r.status_code == 200, r.text
    assert r.json() == [{"id": 1}]


async def test_uuid_case_insensitive(client, world, fake_odoo):
    fake_odoo.call_result = [{"id": 1}]
    r = await client.post(
        call_url(world["a1"]["app"]["uuid"].upper()), json={}, headers=world["a1"]["key"]
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        call_url("{" + world["a1"]["app"]["uuid"] + "}"),
        json={},
        headers=world["a1"]["key"],
    )
    assert r.status_code == 200, r.text


async def test_key_of_other_app_401(client, world, fake_odoo):
    r = await client.post(
        call_url(world["a2"]["app"]["uuid"]), json={}, headers=world["a1"]["key"]
    )
    assert r.status_code == 401
    assert r.json()["name"] == "apik_middleware.InvalidApiKey"
    assert fake_odoo.calls == []
    async with main.app.state.session_factory() as session:
        count = (await session.execute(text("SELECT count(*) FROM call_logs"))).scalar()
    assert count == 0


async def test_bad_or_unknown_uuid_401(client, world, fake_odoo):
    unknown_key = await client.post(
        call_url(world["a1"]["app"]["uuid"]), json={}, headers={"X-API-Key": "nope"}
    )
    assert unknown_key.status_code == 401
    expected = unknown_key.json()
    assert set(expected) == KEYS
    for bad in ("not-a-uuid", str(uuid.uuid4()), world["a2"]["app"]["uuid"]):
        r = await client.post(call_url(bad), json={}, headers=world["a1"]["key"])
        assert r.status_code == 401, bad
        assert r.json() == expected, bad
    assert fake_odoo.calls == []
    async with main.app.state.session_factory() as session:
        count = (await session.execute(text("SELECT count(*) FROM call_logs"))).scalar()
    assert count == 0


async def test_old_route_gone(client, world):
    r = await client.post(
        "/json/2/res.partner/search_read", json={}, headers=world["a1"]["key"]
    )
    assert r.status_code == 404


async def test_existing_apps_backfilled(client, world):
    async with main.app.state.session_factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT count(*), count(uuid), count(DISTINCT uuid) FROM apps"
                )
            )
        ).one()
    total, with_uuid, distinct = row
    assert total >= 2
    assert with_uuid == total
    assert distinct == total
