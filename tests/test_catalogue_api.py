"""Model catalogue: sync from Odoo, manual models, access rules, sync triggers."""

import pytest

from domain.errors import OdooAuthFailed, OdooTimeout, OdooUnreachable
from domain.odoo import OdooModelInfo

P = OdooModelInfo("res.partner", "Contact")
S = OdooModelInfo("sale.order", "Sales Order")
C = OdooModelInfo("crm.lead", "Lead")


def models_url(instance_id: int) -> str:
    return f"/instances/{instance_id}/models"


async def sync(client, user, instance_id: int):
    return await client.post(f"{models_url(instance_id)}/sync", headers=user.headers)


async def listing(client, user, instance_id: int) -> list[dict]:
    r = await client.get(models_url(instance_id), headers=user.headers)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
async def world(make_user, make_instance):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    return alice, inst["id"]


async def test_create_instance_syncs_models(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.models = [S, P]
    inst = await make_instance(alice)
    assert inst["models_synced_at"] is not None
    assert inst["models_sync_error"] is None
    entries = await listing(client, alice, inst["id"])
    assert [e["model"] for e in entries] == ["res.partner", "sale.order"]
    assert all(e["source"] == "sync" and e["is_available"] for e in entries)


async def test_create_succeeds_when_sync_fails(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.error = OdooUnreachable("Cannot reach Odoo: boom")
    inst = await make_instance(alice)
    assert inst["models_sync_error"] == "Cannot reach Odoo: boom"
    assert inst["models_synced_at"] is None
    assert await listing(client, alice, inst["id"]) == []


async def test_sync_counts(client, world, fake_odoo):
    alice, inst = world
    fake_odoo.models = [P, S]
    assert (await sync(client, alice, inst)).status_code == 200
    fake_odoo.models = [OdooModelInfo("sale.order", "Orders"), C]
    r = await sync(client, alice, inst)
    assert r.status_code == 200
    body = r.json()
    assert (body["added"], body["updated"], body["unavailable"], body["total"]) == (1, 1, 1, 2)
    assert body["synced_at"]
    by_model = {e["model"]: e for e in await listing(client, alice, inst)}
    assert by_model["res.partner"]["is_available"] is False
    assert by_model["sale.order"]["name"] == "Orders"


async def test_failed_sync_keeps_catalogue(client, world, fake_odoo):
    alice, inst = world
    fake_odoo.models = [P, S]
    await sync(client, alice, inst)
    before = await listing(client, alice, inst)
    synced_at = (await client.get(f"/instances/{inst}", headers=alice.headers)).json()[
        "models_synced_at"
    ]

    fake_odoo.error = OdooAuthFailed()
    r = await sync(client, alice, inst)
    assert r.status_code == 502
    assert r.json()["detail"] == "Odoo rejected the instance credentials"
    assert await listing(client, alice, inst) == before
    detail = (await client.get(f"/instances/{inst}", headers=alice.headers)).json()
    assert detail["models_synced_at"] == synced_at
    assert detail["models_sync_error"] == "Odoo rejected the instance credentials"

    fake_odoo.error = OdooTimeout()
    assert (await sync(client, alice, inst)).status_code == 504

    fake_odoo.error = None
    assert (await sync(client, alice, inst)).status_code == 200
    detail = (await client.get(f"/instances/{inst}", headers=alice.headers)).json()
    assert detail["models_sync_error"] is None


async def test_manual_model_lifecycle(client, world, fake_odoo):
    alice, inst = world
    r = await client.post(
        models_url(inst), headers=alice.headers, json={"model": "x_custom.thing", "name": "Thing"}
    )
    assert r.status_code == 201
    assert r.json()["source"] == "manual"

    def entry(entries):
        return next(e for e in entries if e["model"] == "x_custom.thing")

    fake_odoo.models = [P]
    await sync(client, alice, inst)
    e = entry(await listing(client, alice, inst))
    assert e["source"] == "manual" and e["is_available"] is True

    fake_odoo.models = [P, OdooModelInfo("x_custom.thing", "Thing")]
    await sync(client, alice, inst)
    assert entry(await listing(client, alice, inst))["source"] == "sync"

    fake_odoo.models = [P]
    await sync(client, alice, inst)
    e = entry(await listing(client, alice, inst))
    assert e["is_available"] is False


async def test_add_manual_validation(client, world):
    alice, inst = world
    for bad in ("Res.Partner", "res..partner"):
        r = await client.post(models_url(inst), headers=alice.headers, json={"model": bad})
        assert r.status_code == 422
    ok = await client.post(models_url(inst), headers=alice.headers, json={"model": "res.partner"})
    assert ok.status_code == 201
    dup = await client.post(models_url(inst), headers=alice.headers, json={"model": "res.partner"})
    assert dup.status_code == 409
    assert dup.json()["field"] == "model"


async def test_delete_rules(client, world, fake_odoo):
    alice, inst = world
    manual = (
        await client.post(models_url(inst), headers=alice.headers, json={"model": "x_a.b"})
    ).json()
    fake_odoo.models = [P]
    await sync(client, alice, inst)
    synced = next(e for e in await listing(client, alice, inst) if e["model"] == "res.partner")

    r = await client.delete(f"{models_url(inst)}/{manual['id']}", headers=alice.headers)
    assert r.status_code == 204
    r = await client.delete(f"{models_url(inst)}/{synced['id']}", headers=alice.headers)
    assert r.status_code == 409
    r = await client.delete(f"{models_url(inst)}/99999", headers=alice.headers)
    assert r.status_code == 404


async def test_member_reads_catalogue_only(client, make_user, make_app, world):
    alice, inst = world
    bob, carol = await make_user("bob"), await make_user("carol")
    app = await make_app(alice, inst)
    r = await client.post(
        f"/instances/{inst}/apps/{app['id']}/members", headers=alice.headers, json={"user": "bob"}
    )
    assert r.status_code == 201
    entry = (
        await client.post(models_url(inst), headers=alice.headers, json={"model": "x_a.b"})
    ).json()

    assert (await client.get(models_url(inst), headers=bob.headers)).status_code == 200
    assert (await sync(client, bob, inst)).status_code == 403
    r = await client.post(models_url(inst), headers=bob.headers, json={"model": "x_c.d"})
    assert r.status_code == 403
    r = await client.delete(f"{models_url(inst)}/{entry['id']}", headers=bob.headers)
    assert r.status_code == 403

    assert (await client.get(models_url(inst), headers=carol.headers)).status_code == 404
    assert (await sync(client, carol, inst)).status_code == 404
    r = await client.post(models_url(inst), headers=carol.headers, json={"model": "x_c.d"})
    assert r.status_code == 404
    r = await client.delete(f"{models_url(inst)}/{entry['id']}", headers=carol.headers)
    assert r.status_code == 404


async def test_update_triggers_sync_only_on_connection_fields(client, world, fake_odoo):
    alice, inst = world
    calls = fake_odoo.list_calls
    r = await client.patch(f"/instances/{inst}", headers=alice.headers, json={"name": "x"})
    assert r.status_code == 200
    assert fake_odoo.list_calls == calls
    r = await client.patch(f"/instances/{inst}", headers=alice.headers, json={"api_key": "k2"})
    assert r.status_code == 200
    assert fake_odoo.list_calls == calls + 1
    assert fake_odoo.instances[-1].api_key == "k2"
