"""Characterisation of existing behaviour: proves the test harness works."""


async def test_owner_sees_created_instance_and_app(client, make_user, make_instance, make_app):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    r = await client.get(f"/instances/{inst['id']}/apps", headers=alice.headers)
    assert r.status_code == 200
    assert [a["id"] for a in r.json()] == [app["id"]]


async def test_stranger_gets_404(client, make_user, make_instance):
    alice, bob = await make_user("alice"), await make_user("bob")
    inst = await make_instance(alice)
    r = await client.get(f"/instances/{inst['id']}", headers=bob.headers)
    assert r.status_code == 404
