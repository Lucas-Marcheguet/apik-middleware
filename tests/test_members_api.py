"""Instance admins and app members management routes."""

import pytest


@pytest.fixture
async def world(make_user, make_instance, make_app):
    """Alice is the only admin of an instance with one app; Bob has no link."""
    alice, bob = await make_user("alice"), await make_user("bob")
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    return alice, bob, inst["id"], app["id"]


def admins_url(instance_id: int) -> str:
    return f"/instances/{instance_id}/admins"


def members_url(instance_id: int, app_id: int) -> str:
    return f"/instances/{instance_id}/apps/{app_id}/members"


async def test_admin_adds_admin_by_username(client, world):
    alice, bob, inst, _ = world
    r = await client.post(admins_url(inst), headers=alice.headers, json={"user": "bob"})
    assert r.status_code == 201
    assert r.json() == {"id": bob.id, "username": "bob", "email": "bob@test.io"}

    r = await client.get(admins_url(inst), headers=alice.headers)
    assert r.status_code == 200
    assert [u["username"] for u in r.json()] == ["alice", "bob"]


async def test_admin_adds_member_by_email(client, world):
    alice, bob, inst, app = world
    r = await client.post(
        members_url(inst, app), headers=alice.headers, json={"user": "bob@test.io"}
    )
    assert r.status_code == 201
    assert r.json()["id"] == bob.id

    r = await client.get(members_url(inst, app), headers=alice.headers)
    assert [u["username"] for u in r.json()] == ["bob"]


async def test_username_match_wins_over_email(client, world, make_user):
    alice, _, inst, _ = world
    by_username = await make_user("carol@test.io", email="c1@test.io")
    await make_user("dave", email="carol@test.io")
    r = await client.post(
        admins_url(inst), headers=alice.headers, json={"user": "carol@test.io"}
    )
    assert r.status_code == 201
    assert r.json()["id"] == by_username.id


async def test_unknown_user_404(client, world):
    alice, _, inst, app = world
    r = await client.post(admins_url(inst), headers=alice.headers, json={"user": "nobody"})
    assert r.status_code == 404
    assert r.json()["detail"] == "User not found"
    r = await client.post(
        members_url(inst, app), headers=alice.headers, json={"user": "nobody"}
    )
    assert r.status_code == 404


async def test_duplicate_admin_409(client, world):
    alice, _, inst, _ = world
    r = await client.post(admins_url(inst), headers=alice.headers, json={"user": "alice"})
    assert r.status_code == 409
    assert r.json() == {
        "detail": "User is already an admin of this instance",
        "field": "user",
    }


async def test_duplicate_member_409(client, world):
    alice, _, inst, app = world
    for expected in (201, 409):
        r = await client.post(
            members_url(inst, app), headers=alice.headers, json={"user": "bob"}
        )
        assert r.status_code == expected
    assert r.json()["detail"] == "User is already a member of this app"


async def test_remove_last_admin_409(client, world):
    alice, _, inst, _ = world
    r = await client.delete(f"{admins_url(inst)}/{alice.id}", headers=alice.headers)
    assert r.status_code == 409
    assert r.json()["detail"] == "An instance must keep at least one admin"


async def test_admin_can_remove_self_when_another_admin_remains(client, world):
    alice, bob, inst, _ = world
    await client.post(admins_url(inst), headers=alice.headers, json={"user": "bob"})
    r = await client.delete(f"{admins_url(inst)}/{alice.id}", headers=alice.headers)
    assert r.status_code == 204
    r = await client.get(f"/instances/{inst}", headers=alice.headers)
    assert r.status_code == 404
    r = await client.get(admins_url(inst), headers=bob.headers)
    assert [u["username"] for u in r.json()] == ["bob"]


async def test_remove_non_admin_or_non_member_404(client, world):
    alice, bob, inst, app = world
    r = await client.delete(f"{admins_url(inst)}/{bob.id}", headers=alice.headers)
    assert r.status_code == 404
    r = await client.delete(f"{members_url(inst, app)}/{bob.id}", headers=alice.headers)
    assert r.status_code == 404


async def test_admin_removes_member(client, world):
    alice, bob, inst, app = world
    await client.post(members_url(inst, app), headers=alice.headers, json={"user": "bob"})
    r = await client.delete(f"{members_url(inst, app)}/{bob.id}", headers=alice.headers)
    assert r.status_code == 204
    r = await client.get(members_url(inst, app), headers=alice.headers)
    assert r.json() == []


async def test_member_cannot_manage_members(client, world):
    alice, bob, inst, app = world
    await client.post(members_url(inst, app), headers=alice.headers, json={"user": "bob"})
    for r in (
        await client.get(admins_url(inst), headers=bob.headers),
        await client.get(members_url(inst, app), headers=bob.headers),
        await client.post(members_url(inst, app), headers=bob.headers, json={"user": "alice"}),
        await client.delete(f"{admins_url(inst)}/{alice.id}", headers=bob.headers),
    ):
        assert r.status_code == 403
        assert r.json()["detail"] == "Instance admin rights required"


async def test_stranger_gets_404_on_member_routes(client, world):
    _, bob, inst, app = world
    for r in (
        await client.get(admins_url(inst), headers=bob.headers),
        await client.post(admins_url(inst), headers=bob.headers, json={"user": "bob"}),
        await client.get(members_url(inst, app), headers=bob.headers),
        await client.post(members_url(inst, app), headers=bob.headers, json={"user": "bob"}),
    ):
        assert r.status_code == 404


async def test_app_of_another_instance_404(client, world, make_instance, make_app):
    alice, _, inst, _ = world
    other_inst = await make_instance(alice, name="other")
    foreign_app = await make_app(alice, other_inst["id"])
    r = await client.get(members_url(inst, foreign_app["id"]), headers=alice.headers)
    assert r.status_code == 404


async def test_unknown_field_rejected(client, world):
    alice, _, inst, _ = world
    r = await client.post(
        admins_url(inst), headers=alice.headers, json={"user": "bob", "role": "x"}
    )
    assert r.status_code == 422


async def test_empty_identifier_rejected(client, world):
    alice, _, inst, _ = world
    r = await client.post(admins_url(inst), headers=alice.headers, json={"user": ""})
    assert r.status_code == 422
