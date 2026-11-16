PRIVATE_MESSAGE = (
    "Private, loopback, link-local, multicast and unspecified addresses are not allowed"
)


async def test_private_url_refused_on_create_and_update(client, make_user, make_instance):
    alice = await make_user("alice")
    body = {
        "name": "x",
        "odoo_db": "db",
        "url": "http://10.0.0.1",
        "api_type": "json-2",
        "api_key": "k",
    }
    r = await client.post("/instances", headers=alice.headers, json=body)
    assert r.status_code == 422
    assert r.json()["invalid_fields"] == [{"field": "url", "message": PRIVATE_MESSAGE}]

    inst = await make_instance(alice)
    url = f"/instances/{inst['id']}"
    r = await client.patch(url, headers=alice.headers, json={"url": "http://10.0.0.1"})
    assert r.status_code == 422
    assert r.json()["invalid_fields"] == [{"field": "url", "message": PRIVATE_MESSAGE}]
    r = await client.get(url, headers=alice.headers)
    assert r.json()["url"] == inst["url"]
