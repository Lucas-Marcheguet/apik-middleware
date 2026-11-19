"""Admin / member / stranger visibility on instance, app and API key routes."""

from dataclasses import dataclass

import pytest

from conftest import AuthUser


@dataclass
class World:
    alice: AuthUser  # admin (instance creator)
    bob: AuthUser  # member of A1 and A2
    carol: AuthUser  # stranger
    inst: int
    a1: int
    a2: int
    a3: int


@pytest.fixture
async def world(client, make_user, make_instance, make_app) -> World:
    alice, bob, carol = (
        await make_user("alice"),
        await make_user("bob"),
        await make_user("carol"),
    )
    inst = (await make_instance(alice))["id"]
    a1, a2, a3 = [(await make_app(alice, inst, name=n))["id"] for n in ("a1", "a2", "a3")]
    for app_id in (a1, a2):
        r = await client.post(
            f"/instances/{inst}/apps/{app_id}/members",
            headers=alice.headers,
            json={"user": "bob"},
        )
        assert r.status_code == 201
    return World(alice, bob, carol, inst, a1, a2, a3)


async def test_member_lists_instance_with_member_role(client, world):
    r = await client.get("/instances", headers=world.bob.headers)
    assert r.status_code == 200
    assert [(i["id"], i["role"]) for i in r.json()] == [(world.inst, "member")]
    r = await client.get(f"/instances/{world.inst}", headers=world.bob.headers)
    assert r.status_code == 200
    assert r.json()["role"] == "member"


async def test_admin_role_on_owned_instance(client, world, make_instance):
    r = await client.get("/instances", headers=world.alice.headers)
    assert [(i["id"], i["role"]) for i in r.json()] == [(world.inst, "admin")]
    created = await make_instance(world.alice, name="second")
    assert created["role"] == "admin"
    r = await client.patch(
        f"/instances/{world.inst}", headers=world.alice.headers, json={"name": "renamed"}
    )
    assert r.status_code == 200
    assert r.json()["role"] == "admin"


async def test_member_sees_only_his_apps(client, world):
    r = await client.get(f"/instances/{world.inst}/apps", headers=world.bob.headers)
    assert r.status_code == 200
    assert {a["id"] for a in r.json()} == {world.a1, world.a2}


async def test_member_cannot_see_other_app(client, world):
    r = await client.get(
        f"/instances/{world.inst}/apps/{world.a3}", headers=world.bob.headers
    )
    assert r.status_code == 404
    r = await client.get(
        f"/instances/{world.inst}/apps/{world.a1}", headers=world.bob.headers
    )
    assert r.status_code == 200


async def test_admin_also_member_sees_all_apps(client, world):
    r = await client.post(
        f"/instances/{world.inst}/apps/{world.a1}/members",
        headers=world.alice.headers,
        json={"user": "alice"},
    )
    assert r.status_code == 201
    r = await client.get(f"/instances/{world.inst}/apps", headers=world.alice.headers)
    assert sorted(a["id"] for a in r.json()) == sorted([world.a1, world.a2, world.a3])
    r = await client.get("/instances", headers=world.alice.headers)
    assert [(i["id"], i["role"]) for i in r.json()] == [(world.inst, "admin")]


async def test_member_forbidden_on_admin_actions(client, world):
    base = f"/instances/{world.inst}"
    h = world.bob.headers
    for r in (
        await client.patch(base, headers=h, json={"name": "x"}),
        await client.delete(base, headers=h),
        await client.post(f"{base}/apps", headers=h, json={"name": "new"}),
        await client.patch(f"{base}/apps/{world.a1}", headers=h, json={"name": "x"}),
        await client.delete(f"{base}/apps/{world.a1}", headers=h),
    ):
        assert r.status_code == 403, r.request.url
        assert r.json()["detail"] == "Instance admin rights required"


async def test_stranger_404_everywhere(client, world):
    base = f"/instances/{world.inst}"
    h = world.carol.headers
    for r in (
        await client.get(base, headers=h),
        await client.patch(base, headers=h, json={"name": "x"}),
        await client.get(f"{base}/apps", headers=h),
        await client.get(f"{base}/apps/{world.a1}", headers=h),
        await client.get(f"{base}/apps/{world.a1}/api-keys", headers=h),
    ):
        assert r.status_code == 404, r.request.url


async def test_member_manages_keys_of_his_app(client, world):
    keys = f"/instances/{world.inst}/apps/{world.a1}/api-keys"
    h = world.bob.headers
    r = await client.post(keys, headers=h)
    assert r.status_code == 201
    key_id = r.json()["id"]
    r = await client.get(keys, headers=h)
    assert r.status_code == 200
    assert [k["id"] for k in r.json()] == [key_id]
    r = await client.delete(f"{keys}/{key_id}", headers=h)
    assert r.status_code == 204
    r = await client.get(f"/instances/{world.inst}/apps/{world.a3}/api-keys", headers=h)
    assert r.status_code == 404


async def test_list_all_visible_apps(client, world, make_instance, make_app):
    # An app on another instance of Alice: Bob must not see it.
    other = (await make_instance(world.alice, name="other"))["id"]
    a4 = (await make_app(world.alice, other, name="a4"))["id"]

    r = await client.get("/apps", headers=world.alice.headers)
    assert r.status_code == 200
    assert [a["id"] for a in r.json()] == [world.a1, world.a2, world.a3, a4]
    r = await client.get("/apps", headers=world.bob.headers)
    assert [a["id"] for a in r.json()] == [world.a1, world.a2]
    r = await client.get("/apps", headers=world.carol.headers)
    assert r.json() == []

    await client.post(
        f"/instances/{world.inst}/apps/{world.a1}/members",
        headers=world.alice.headers,
        json={"user": "alice"},
    )
    r = await client.get("/apps", headers=world.alice.headers)
    assert [a["id"] for a in r.json()] == [world.a1, world.a2, world.a3, a4]


async def test_list_all_visible_apps_ordered_by_instance_then_name(
    client, make_user, make_instance, make_app
):
    alice = await make_user("alice")
    i1 = (await make_instance(alice, name="i1"))["id"]
    i2 = (await make_instance(alice, name="i2"))["id"]
    z1 = (await make_app(alice, i1, name="zeta"))["id"]
    b2 = (await make_app(alice, i2, name="beta"))["id"]
    a1 = (await make_app(alice, i1, name="alpha"))["id"]
    r = await client.get("/apps", headers=alice.headers)
    assert [a["id"] for a in r.json()] == [a1, z1, b2]


async def test_list_all_visible_apps_requires_session(client):
    r = await client.get("/apps")
    assert r.status_code == 401


async def test_member_loses_instance_when_last_app_deleted(client, world):
    base = f"/instances/{world.inst}"
    a = world.alice.headers
    r = await client.delete(f"{base}/apps/{world.a2}/members/{world.bob.id}", headers=a)
    assert r.status_code == 204
    r = await client.delete(f"{base}/apps/{world.a1}", headers=a)
    assert r.status_code == 204
    r = await client.get("/instances", headers=world.bob.headers)
    assert r.json() == []
    r = await client.get(base, headers=world.bob.headers)
    assert r.status_code == 404
