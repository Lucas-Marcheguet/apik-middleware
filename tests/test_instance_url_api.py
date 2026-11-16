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


INVALID_MESSAGE = "URL must use http or https and include a host"


async def test_bad_port_refused_on_create_and_update(client, make_user, make_instance, fake_odoo):
    alice = await make_user("alice")
    body = {
        "name": "x",
        "odoo_db": "db",
        "url": "https://odoo.example.com:8o69",
        "api_type": "json-2",
        "api_key": "k",
    }
    r = await client.post("/instances", headers=alice.headers, json=body)
    assert r.status_code == 422
    assert r.json()["invalid_fields"] == [{"field": "url", "message": INVALID_MESSAGE}]
    r = await client.get("/instances", headers=alice.headers)
    assert r.json() == []  # nothing saved

    inst = await make_instance(alice)
    url = f"/instances/{inst['id']}"
    r = await client.patch(
        url, headers=alice.headers, json={"url": "https://odoo.example.com:8o69"}
    )
    assert r.status_code == 422
    assert r.json()["invalid_fields"] == [{"field": "url", "message": INVALID_MESSAGE}]
    r = await client.get(url, headers=alice.headers)
    assert r.json()["url"] == inst["url"]
    assert len(fake_odoo.instances) == 1  # only the valid create synced
