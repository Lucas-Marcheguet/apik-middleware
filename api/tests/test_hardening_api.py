"""Hardening: bounded database ids and the allow-list lock mode."""

from sqlalchemy.dialects import postgresql

from adapters.sqlalchemy.catalogue import SqlCatalogueRepository

HUGE = 2**31


async def test_huge_path_id_is_422(client, make_user):
    alice = await make_user("alice")
    for bad in (HUGE, 0):
        r = await client.get(f"/instances/{bad}", headers=alice.headers)
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == "Missing or invalid fields"


async def test_huge_body_ids_are_422(client, make_user, make_instance, make_app, fake_odoo):
    alice = await make_user("alice")
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    base = f"/instances/{inst['id']}"
    keys = f"{base}/apps/{app['id']}/api-keys"
    cases = [
        client.patch(
            f"{base}/models/allowed",
            json={"model_ids": [HUGE], "allowed": True},
            headers=alice.headers,
        ),
        client.put(
            f"{keys}/1/permissions",
            json=[{"model_id": HUGE, "rights": []}],
            headers=alice.headers,
        ),
        client.post(keys, json={"copy_permissions_from": HUGE}, headers=alice.headers),
    ]
    for call in cases:
        r = await call
        assert r.status_code == 422, r.text


def test_set_allowed_uses_key_share_lock():
    query = SqlCatalogueRepository._allowed_lock_query(1, {1, 2})
    sql = str(query.compile(dialect=postgresql.dialect()))
    assert "FOR NO KEY UPDATE" in sql
