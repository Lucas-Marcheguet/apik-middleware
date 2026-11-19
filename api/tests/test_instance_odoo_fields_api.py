"""odoo_login on instances (admin-only) and the models sync status fields."""

import pytest

LOGIN_REQUIRED = "odoo_login is required when api_type is xmlrpc"


def messages(response) -> list[str]:
    return [e["message"] for e in response.json()["invalid_fields"]]


async def test_xmlrpc_create_requires_login(client, make_user, make_instance):
    alice = await make_user("alice")
    body = {
        "name": "x",
        "odoo_db": "db",
        "url": "https://odoo.test",
        "api_type": "xmlrpc",
        "api_key": "k",
    }
    r = await client.post("/instances", headers=alice.headers, json=body)
    assert r.status_code == 422
    assert any(LOGIN_REQUIRED in m for m in messages(r))

    r = await client.post(
        "/instances", headers=alice.headers, json={**body, "odoo_login": "bot@acme.test"}
    )
    assert r.status_code == 201
    assert r.json()["odoo_login"] == "bot@acme.test"


async def test_json2_create_without_login(make_user, make_instance):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    assert inst["odoo_login"] is None


async def test_switch_to_xmlrpc_requires_login(client, make_user, make_instance):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    url = f"/instances/{inst['id']}"

    r = await client.patch(url, headers=alice.headers, json={"api_type": "xmlrpc"})
    assert r.status_code == 422

    r = await client.patch(
        url, headers=alice.headers, json={"api_type": "xmlrpc", "odoo_login": "bot"}
    )
    assert r.status_code == 200
    assert r.json()["odoo_login"] == "bot"


async def test_null_login_rejected_on_patch(client, make_user, make_instance):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    r = await client.patch(
        f"/instances/{inst['id']}", headers=alice.headers, json={"odoo_login": None}
    )
    assert r.status_code == 422


async def test_member_never_sees_login(client, make_user, make_instance, make_app):
    alice, bob = await make_user("alice"), await make_user("bob")
    inst = await make_instance(alice, api_type="xmlrpc", odoo_login="bot")
    app = await make_app(alice, inst["id"])
    r = await client.post(
        f"/instances/{inst['id']}/apps/{app['id']}/members",
        headers=alice.headers,
        json={"user": "bob"},
    )
    assert r.status_code == 201

    r = await client.get(f"/instances/{inst['id']}", headers=bob.headers)
    assert r.status_code == 200
    assert "odoo_login" not in r.json()

    r = await client.get("/instances", headers=bob.headers)
    assert r.status_code == 200
    assert len(r.json()) == 1
    assert "odoo_login" not in r.json()[0]

    r = await client.get(f"/instances/{inst['id']}", headers=alice.headers)
    assert r.json()["odoo_login"] == "bot"


async def test_sync_status_fields_present(make_user, make_instance):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    assert "models_synced_at" in inst
    assert "models_sync_error" in inst


def test_openapi_instance_response_lists_fields():
    from main import app

    schema = app.openapi()["components"]["schemas"]["InstanceResponse"]
    for name in ("id", "role", "odoo_login", "models_synced_at", "models_sync_error"):
        assert name in schema["properties"]


BASE_BODY = {
    "name": "x",
    "odoo_db": "db",
    "url": "https://odoo.test",
    "api_type": "json-2",
    "api_key": "k",
}


@pytest.mark.parametrize(
    "field, value",
    [
        ("api_key", "abc "),
        ("api_key", " abc"),
        ("api_key", "ab c"),
        ("api_key", "abc\r\n"),
        ("api_key", "abc\x00"),
        ("api_key", "abcé"),
        ("odoo_db", " db"),
        ("odoo_db", "db "),
        ("odoo_db", "d\nb"),
        ("odoo_db", "db\x7f"),
        ("odoo_login", "bot "),
        ("odoo_login", "\tbot"),
        ("odoo_login", "b\x00ot"),
    ],
)
async def test_whitespace_and_control_characters_refused(
    client, make_user, make_instance, field, value
):
    alice = await make_user("alice")
    r = await client.post(
        "/instances", headers=alice.headers, json={**BASE_BODY, field: value}
    )
    assert r.status_code == 422, r.text
    assert [e["field"] for e in r.json()["invalid_fields"]] == [field]
    assert value not in r.text  # the input is never echoed

    inst = await make_instance(alice, name="ok")
    r = await client.patch(
        f"/instances/{inst['id']}", headers=alice.headers, json={field: value}
    )
    assert r.status_code == 422, r.text
    assert [e["field"] for e in r.json()["invalid_fields"]] == [field]


async def test_inner_spaces_allowed_in_db_and_login(client, make_user):
    alice = await make_user("alice")
    r = await client.post(
        "/instances",
        headers=alice.headers,
        json={**BASE_BODY, "odoo_db": "my db", "odoo_login": "John Doe"},
    )
    assert r.status_code == 201, r.text
