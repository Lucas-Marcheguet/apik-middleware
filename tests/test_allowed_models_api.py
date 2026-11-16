"""Allow-list: instance_models.is_allowed starts false and survives syncs."""

from sqlalchemy import text

import main
from domain.odoo import OdooModelInfo

P = OdooModelInfo("res.partner", "Contact")


def models_url(instance_id: int) -> str:
    return f"/instances/{instance_id}/models"


async def test_models_start_not_allowed(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.models = [P]
    inst = await make_instance(alice)
    r = await client.post(
        models_url(inst["id"]),
        json={"model": "x_custom.thing", "name": "Thing"},
        headers=alice.headers,
    )
    assert r.status_code == 201, r.text
    r = await client.get(models_url(inst["id"]), headers=alice.headers)
    entries = r.json()
    assert {e["model"] for e in entries} == {"res.partner", "x_custom.thing"}
    assert all(e["is_allowed"] is False for e in entries)


async def test_sync_keeps_is_allowed(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.models = [P]
    inst = await make_instance(alice)
    async with main.app.state.session_factory() as session:
        await session.execute(
            text("UPDATE instance_models SET is_allowed = true WHERE model = 'res.partner'")
        )
        await session.commit()
    r = await client.post(f"{models_url(inst['id'])}/sync", headers=alice.headers)
    assert r.status_code == 200, r.text
    r = await client.get(models_url(inst["id"]), headers=alice.headers)
    assert [e["is_allowed"] for e in r.json()] == [True]
