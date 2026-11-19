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


X = OdooModelInfo("x_custom.thing", "Thing")


async def _ids(client, inst_id, headers) -> dict[str, int]:
    r = await client.get(models_url(inst_id), headers=headers)
    assert r.status_code == 200, r.text
    return {e["model"]: e["id"] for e in r.json()}


async def _entries(client, inst_id, headers) -> dict[str, dict]:
    r = await client.get(models_url(inst_id), headers=headers)
    return {e["model"]: e for e in r.json()}


async def test_admin_allows_and_withdraws(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.models = [P, X]
    inst = await make_instance(alice)
    ids = await _ids(client, inst["id"], alice.headers)
    url = f"{models_url(inst['id'])}/allowed"

    r = await client.patch(
        url,
        json={"model_ids": [ids["res.partner"], ids["x_custom.thing"]], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 2}
    entries = await _entries(client, inst["id"], alice.headers)
    assert all(e["is_allowed"] for e in entries.values())

    r = await client.patch(
        url, json={"model_ids": [ids["res.partner"]], "allowed": False}, headers=alice.headers
    )
    assert r.status_code == 200, r.text
    entries = await _entries(client, inst["id"], alice.headers)
    assert entries["res.partner"]["is_allowed"] is False
    assert entries["x_custom.thing"]["is_allowed"] is True


async def test_allow_unavailable_model(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.models = [P, X]
    inst = await make_instance(alice)
    fake_odoo.models = [P]
    r = await client.post(f"{models_url(inst['id'])}/sync", headers=alice.headers)
    assert r.status_code == 200, r.text
    entries = await _entries(client, inst["id"], alice.headers)
    assert entries["x_custom.thing"]["is_available"] is False
    r = await client.patch(
        f"{models_url(inst['id'])}/allowed",
        json={"model_ids": [entries["x_custom.thing"]["id"]], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    entries = await _entries(client, inst["id"], alice.headers)
    assert entries["x_custom.thing"]["is_allowed"] is True


async def test_unknown_ids_change_nothing(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    fake_odoo.models = [P]
    inst = await make_instance(alice)
    other = await make_instance(alice, name="other")
    mine = await _ids(client, inst["id"], alice.headers)
    foreign = await _ids(client, other["id"], alice.headers)
    r = await client.patch(
        f"{models_url(inst['id'])}/allowed",
        json={"model_ids": [mine["res.partner"], foreign["res.partner"]], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 422, r.text
    assert r.json()["invalid_fields"][0]["field"] == "model_ids"
    entries = await _entries(client, inst["id"], alice.headers)
    assert entries["res.partner"]["is_allowed"] is False


async def test_member_cannot_change_allowlist(
    client, make_user, make_instance, make_app, fake_odoo
):
    alice = await make_user("alice")
    bob = await make_user("bob")
    carol = await make_user("carol")
    fake_odoo.models = [P]
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    r = await client.post(
        f"/instances/{inst['id']}/apps/{app['id']}/members",
        headers=alice.headers,
        json={"user": "bob"},
    )
    assert r.status_code == 201, r.text
    ids = await _ids(client, inst["id"], alice.headers)
    url = f"{models_url(inst['id'])}/allowed"
    body = {"model_ids": [ids["res.partner"]], "allowed": True}
    assert (await client.patch(url, json=body, headers=bob.headers)).status_code == 403
    assert (await client.patch(url, json=body, headers=carol.headers)).status_code == 404
    entries = await _entries(client, inst["id"], bob.headers)
    assert entries["res.partner"]["is_allowed"] is False
    assert entries["res.partner"]["key_count"] is None


async def test_admin_sees_key_count(client, make_user, make_instance, make_app, fake_odoo):
    from sqlalchemy import insert

    from adapters.sqlalchemy.models.permission import api_key_permissions

    alice = await make_user("alice")
    fake_odoo.models = [P, X]
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    ids = await _ids(client, inst["id"], alice.headers)
    key_ids = []
    for _ in range(2):
        r = await client.post(
            f"/instances/{inst['id']}/apps/{app['id']}/api-keys",
            headers=alice.headers,
            json={},
        )
        assert r.status_code == 201, r.text
        key_ids.append(r.json()["id"])
    pid = ids["res.partner"]
    async with main.app.state.session_factory() as session:
        await session.execute(
            insert(api_key_permissions),
            [
                {"api_key_id": key_ids[0], "instance_model_id": pid, "method": "right:read"},
                {"api_key_id": key_ids[0], "instance_model_id": pid, "method": "right:write"},
                {"api_key_id": key_ids[1], "instance_model_id": pid, "method": "right:read"},
            ],
        )
        await session.commit()
    entries = await _entries(client, inst["id"], alice.headers)
    assert entries["res.partner"]["key_count"] == 2
    assert entries["x_custom.thing"]["key_count"] == 0
