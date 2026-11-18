"""Per-app 24 h debug window: the admin-only switch and its effect on /json/2."""

import json
from datetime import datetime, timedelta, timezone

import main
import pytest
from sqlalchemy import text

from domain.odoo import OdooModelInfo


@pytest.fixture
async def world(client, make_user, make_instance, make_app, fake_odoo):
    fake_odoo.models = [OdooModelInfo("res.partner", "Contact")]
    alice, bob, eve = await make_user("alice"), await make_user("bob"), await make_user("eve")
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    r = await client.post(
        f"/instances/{inst['id']}/apps/{app['id']}/members",
        json={"user": "bob"},
        headers=alice.headers,
    )
    assert r.status_code == 201, r.text
    return alice, bob, eve, inst["id"], app["id"]


def url(inst: int, app: int) -> str:
    return f"/instances/{inst}/apps/{app}/debug"


async def test_admin_enables_debug_for_24h(client, world):
    alice, _, _, inst, app = world
    r = await client.put(url(inst, app), json={"enabled": True}, headers=alice.headers)
    assert r.status_code == 200, r.text
    until = datetime.fromisoformat(r.json()["debug_until"])
    assert until.tzinfo is not None
    now = datetime.now(timezone.utc)
    assert now + timedelta(hours=23, minutes=59) < until < now + timedelta(hours=24, minutes=1)
    # Rendered in APP_TIMEZONE, not UTC.
    assert until.utcoffset() == until.astimezone(main.app.state.settings.tzinfo).utcoffset()


async def test_disable_clears(client, world):
    alice, _, _, inst, app = world
    await client.put(url(inst, app), json={"enabled": True}, headers=alice.headers)
    r = await client.put(url(inst, app), json={"enabled": False}, headers=alice.headers)
    assert r.status_code == 200, r.text
    assert r.json()["debug_until"] is None
    r = await client.get(f"/instances/{inst}/apps/{app}", headers=alice.headers)
    assert r.json()["debug_until"] is None


async def test_member_403_stranger_404(client, world):
    _, bob, eve, inst, app = world
    r = await client.put(url(inst, app), json={"enabled": True}, headers=bob.headers)
    assert r.status_code == 403
    r = await client.put(url(inst, app), json={"enabled": True}, headers=eve.headers)
    assert r.status_code == 404


async def test_debug_enables_payload_capture(client, world, fake_odoo):
    alice, _, _, inst, app = world
    base = f"/instances/{inst}"
    r = await client.get(f"{base}/apps/{app}", headers=alice.headers)
    app_uuid = r.json()["uuid"]
    r = await client.get(f"{base}/models", headers=alice.headers)
    model_id = r.json()[0]["id"]
    r = await client.patch(
        f"{base}/models/allowed",
        json={"model_ids": [model_id], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"{base}/apps/{app}/api-keys", headers=alice.headers)
    key = r.json()
    r = await client.put(
        f"{base}/apps/{app}/api-keys/{key['id']}/permissions",
        json=[{"model_id": model_id, "rights": ["read"]}],
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    fake_odoo.call_result = [{"id": 1}]

    r = await client.put(url(inst, app), json={"enabled": True}, headers=alice.headers)
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/app/{app_uuid}/json/2/res.partner/search_read",
        content=json.dumps({"fields": ["name"]}),
        headers={"X-API-Key": key["key"]},
    )
    assert r.status_code == 200, r.text
    async with main.app.state.session_factory() as session:
        rows = (await session.execute(text("SELECT has_payload FROM call_logs"))).all()
        count = (await session.execute(text("SELECT count(*) FROM call_log_payloads"))).scalar()
    assert [row[0] for row in rows] == [True]
    assert count == 1
