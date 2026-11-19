"""Per-key rights on catalogue models, within the instance allow-list."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

import main
from adapters.sqlalchemy.api_key import SqlApiKeyRepository
from adapters.sqlalchemy.models.api_key import ApiKeyModel
from adapters.sqlalchemy.catalogue import SqlCatalogueRepository
from adapters.sqlalchemy.permission import SqlPermissionRepository
from domain.odoo import OdooModelInfo
from domain.permission import (
    RIGHT_METHODS,
    Right,
    right_for_method,
    right_from_stored,
    stored_method,
)

MODELS = [
    OdooModelInfo("res.partner", "Contact"),
    OdooModelInfo("sale.order", "Sale Order"),
    OdooModelInfo("crm.lead", "Lead"),
]


@dataclass
class World:
    alice: object
    bob: object
    stranger: object
    inst_id: int
    a1_id: int
    k1: int
    k2: int
    ids: dict[str, int]  # model -> entry id
    other_ids: dict[str, int]  # entries of another instance

    @property
    def P(self) -> int:
        return self.ids["res.partner"]

    @property
    def S(self) -> int:
        return self.ids["sale.order"]

    @property
    def C(self) -> int:
        return self.ids["crm.lead"]

    @property
    def url(self) -> str:
        return f"/instances/{self.inst_id}/apps/{self.a1_id}/api-keys/{self.k1}/permissions"


async def _ids(client, inst_id, headers) -> dict[str, int]:
    r = await client.get(f"/instances/{inst_id}/models", headers=headers)
    return {e["model"]: e["id"] for e in r.json()}


@pytest.fixture
async def world(client, make_user, make_instance, make_app, fake_odoo) -> World:
    alice = await make_user("alice")
    bob = await make_user("bob")
    stranger = await make_user("stranger")
    fake_odoo.models = MODELS
    inst = await make_instance(alice)
    other = await make_instance(alice, name="other")
    ids = await _ids(client, inst["id"], alice.headers)
    other_ids = await _ids(client, other["id"], alice.headers)
    r = await client.patch(
        f"/instances/{inst['id']}/models/allowed",
        json={"model_ids": [ids["res.partner"], ids["sale.order"]], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    a1 = await make_app(alice, inst["id"], "a1")
    a2 = await make_app(alice, inst["id"], "a2")
    r = await client.post(
        f"/instances/{inst['id']}/apps/{a1['id']}/members",
        json={"user": bob.username},
        headers=alice.headers,
    )
    assert r.status_code == 201, r.text
    keys = []
    for app in (a1, a2):
        r = await client.post(
            f"/instances/{inst['id']}/apps/{app['id']}/api-keys", headers=alice.headers
        )
        assert r.status_code == 201, r.text
        keys.append(r.json()["id"])
    return World(alice, bob, stranger, inst["id"], a1["id"], keys[0], keys[1], ids, other_ids)


def row(model_id: int, *rights: str) -> dict:
    return {"model_id": model_id, "rights": list(rights)}


async def _put(client, w: World, body, user=None):
    return await client.put(w.url, json=body, headers=(user or w.alice).headers)


async def _get(client, w: World, user=None):
    return await client.get(w.url, headers=(user or w.alice).headers)


async def _stored(w: World, key_id: int | None = None) -> list[tuple[int, str]]:
    async with main.app.state.session_factory() as session:
        result = await session.execute(
            text(
                "SELECT instance_model_id, method FROM api_key_permissions "
                "WHERE api_key_id = :k ORDER BY 1, 2"
            ),
            {"k": key_id or w.k1},
        )
        return [tuple(r) for r in result]


async def _insert_rows(key_id: int, rows: list[tuple[int, str]]) -> None:
    async with main.app.state.session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO api_key_permissions (api_key_id, instance_model_id, method) "
                "VALUES (:k, :m, :method)"
            ),
            [{"k": key_id, "m": m, "method": method} for m, method in rows],
        )
        await session.commit()


def test_right_mapping():
    assert right_for_method("search_read") is Right.READ
    assert right_for_method("create") is Right.CREATE
    assert right_for_method("action_confirm") is None
    assert right_for_method("web_search_read") is None


def test_right_mapping_is_read_only():
    with pytest.raises(TypeError):
        RIGHT_METHODS[Right.READ] = frozenset({"unlink"})  # type: ignore[index]
    assert all(isinstance(methods, frozenset) for methods in RIGHT_METHODS.values())


def test_stored_method_round_trip():
    for right in Right:
        assert stored_method(right) == f"right:{right.value}"
        assert right_from_stored(stored_method(right)) is right
    assert right_from_stored("read") is None  # a per-method row, not a right
    assert right_from_stored("action_confirm") is None
    assert right_from_stored("right:delete") is None  # unknown name


async def test_put_then_get(client, world):
    w = world
    r = await _put(client, w, [row(w.P, "read", "write"), row(w.S, "read")])
    assert r.status_code == 200, r.text
    r = await _get(client, w)
    assert r.status_code == 200, r.text
    assert r.json() == [
        {
            "model_id": w.P,
            "model": "res.partner",
            "is_available": True,
            "is_allowed": True,
            "rights": ["read", "write"],
        },
        {
            "model_id": w.S,
            "model": "sale.order",
            "is_available": True,
            "is_allowed": True,
            "rights": ["read"],
        },
    ]
    assert await _stored(w) == sorted(
        [(w.P, "right:read"), (w.P, "right:write"), (w.S, "right:read")]
    )


async def test_put_replaces_whole_set(client, world):
    w = world
    await _put(client, w, [row(w.P, "read"), row(w.S, "read")])
    r = await _put(client, w, [row(w.S, "create")])
    assert r.status_code == 200, r.text
    r = await _get(client, w)
    assert [(e["model"], e["rights"]) for e in r.json()] == [("sale.order", ["create"])]


async def test_empty_body_clears(client, world):
    w = world
    await _put(client, w, [row(w.P, "read")])
    r = await _put(client, w, [])
    assert r.status_code == 200, r.text
    assert (await _get(client, w)).json() == []


@pytest.mark.parametrize(
    "extra, message",
    [
        (lambda w: row(w.other_ids["res.partner"], "read"), "Unknown model id"),
        (lambda w: row(w.C, "read"), "Model not allowed for apps by the instance: crm.lead"),
    ],
)
async def test_rejections_change_nothing(client, world, extra, message):
    w = world
    await _put(client, w, [row(w.S, "write")])
    before = await _stored(w)
    r = await _put(client, w, [row(w.P, "read"), extra(w)])
    assert r.status_code == 422, r.text
    assert message in str(r.json())
    assert await _stored(w) == before


async def test_duplicate_model_and_rights(client, world):
    w = world
    r = await _put(client, w, [row(w.P, "read"), row(w.P, "write")])
    assert r.status_code == 422, r.text
    assert r.json()["invalid_fields"][0]["field"] == "model_id"
    r = await _put(client, w, [row(w.P, "read", "read")])
    assert r.status_code == 200, r.text
    assert await _stored(w) == [(w.P, "right:read")]


async def test_withdraw_keeps_rights_inactive(client, world):
    w = world
    await _put(client, w, [row(w.P, "read"), row(w.S, "write")])
    r = await client.patch(
        f"/instances/{w.inst_id}/models/allowed",
        json={"model_ids": [w.P], "allowed": False},
        headers=w.alice.headers,
    )
    assert r.status_code == 200, r.text
    got = {e["model"]: e for e in (await _get(client, w)).json()}
    assert got["res.partner"]["is_allowed"] is False
    assert got["res.partner"]["rights"] == ["read"]

    r = await _put(client, w, [row(w.S, "read")])
    assert r.status_code == 200, r.text
    assert (w.P, "right:read") in await _stored(w)

    r = await client.patch(
        f"/instances/{w.inst_id}/models/allowed",
        json={"model_ids": [w.P], "allowed": True},
        headers=w.alice.headers,
    )
    assert r.status_code == 200, r.text
    got = {e["model"]: e["rights"] for e in (await _get(client, w)).json()}
    assert got == {"res.partner": ["read"], "sale.order": ["read"]}


async def test_concurrent_puts_disjoint_bodies(client, world):
    # Concurrent replaces are serialised by the key row lock: the stored set is
    # exactly one of the two bodies, never their union, and neither call fails.
    w = world
    bodies = [[row(w.P, "read")], [row(w.S, "write")]]
    expected = [[(w.P, "right:read")], [(w.S, "right:write")]]
    for _ in range(5):
        await _put(client, w, [])
        responses = await asyncio.gather(*(_put(client, w, body) for body in bodies))
        assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
        assert await _stored(w) in expected


async def test_concurrent_identical_puts(client, world):
    w = world
    for _ in range(5):
        await _put(client, w, [])
        body = [row(w.P, "read", "write")]
        responses = await asyncio.gather(_put(client, w, body), _put(client, w, body))
        assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
        assert await _stored(w) == [(w.P, "right:read"), (w.P, "right:write")]


async def test_replace_lock_reads_committed_state(client, world):
    # The scope is read under the locks, over anything the request's session
    # loaded before: a revocation or a withdrawal committed meanwhile is seen.
    w = world
    async with main.app.state.session_factory() as session:
        # Held, so the identity map keeps them (it holds weak references).
        held_key = await session.get(ApiKeyModel, w.k1)
        held_entry = await SqlCatalogueRepository(session).get_model(w.inst_id, w.P)
        assert held_key.revoked_at is None and held_entry.is_allowed is True
        async with main.app.state.session_factory() as other:
            await SqlApiKeyRepository(other).revoke(w.a1_id, w.k1, datetime.now(UTC))
            await SqlCatalogueRepository(other).set_allowed(w.inst_id, [w.P], False)
        repo = SqlPermissionRepository(session)
        scope = await repo.lock_for_replace(w.k1, w.inst_id)
        await repo.release()
    assert scope.revoked is True
    assert {e.id: e.is_allowed for e in scope.entries} == {w.P: False, w.S: True, w.C: False}


async def test_rows_that_are_not_rights_are_kept(client, world):
    # Per-method rows (phase 2) have no "right:" prefix: not shown, never
    # replaced, copied with the key.
    w = world
    await _put(client, w, [row(w.P, "read")])
    await _insert_rows(w.k1, [(w.P, "read"), (w.P, "action_confirm")])
    got = (await _get(client, w)).json()
    assert [(e["model"], e["rights"]) for e in got] == [("res.partner", ["read"])]

    r = await _put(client, w, [])
    assert r.status_code == 200, r.text
    assert (await _get(client, w)).json() == []
    kept = [(w.P, "action_confirm"), (w.P, "read")]
    assert await _stored(w) == kept

    r = await _create_key(client, w, w.a1_id, {"copy_permissions_from": w.k1})
    assert r.status_code == 201, r.text
    assert await _stored(w, r.json()["id"]) == kept


async def test_unknown_stored_right_is_skipped(client, world, caplog):
    w = world
    await _put(client, w, [row(w.P, "read")])
    await _insert_rows(w.k1, [(w.P, "right:delete")])
    with caplog.at_level(logging.WARNING, logger="adapters.sqlalchemy.permission"):
        r = await _get(client, w)
    assert r.status_code == 200, r.text
    assert [(e["model"], e["rights"]) for e in r.json()] == [("res.partner", ["read"])]
    warnings = [
        rec for rec in caplog.records if rec.name == "adapters.sqlalchemy.permission"
    ]
    assert len(warnings) == 1
    assert "right:delete" in warnings[0].getMessage()


async def test_deleting_manual_model_deletes_its_rights(client, world):
    w = world
    models_url = f"/instances/{w.inst_id}/models"
    r = await client.post(models_url, json={"model": "x_custom.thing"}, headers=w.alice.headers)
    assert r.status_code == 201, r.text
    manual = r.json()["id"]
    r = await client.patch(
        f"{models_url}/allowed",
        json={"model_ids": [manual], "allowed": True},
        headers=w.alice.headers,
    )
    assert r.status_code == 200, r.text
    r = await _put(client, w, [row(w.P, "read"), row(manual, "read", "write")])
    assert r.status_code == 200, r.text

    r = await client.delete(f"{models_url}/{manual}", headers=w.alice.headers)
    assert r.status_code == 204, r.text
    got = (await _get(client, w)).json()
    assert [e["model"] for e in got] == ["res.partner"]
    async with main.app.state.session_factory() as session:
        left = await session.scalar(
            text("SELECT count(*) FROM api_key_permissions WHERE instance_model_id = :m"),
            {"m": manual},
        )
    assert left == 0


async def test_unavailable_model_keeps_its_rights(client, world, fake_odoo):
    w = world
    await _put(client, w, [row(w.P, "read")])
    fake_odoo.models = [m for m in MODELS if m.model != "res.partner"]
    r = await client.post(f"/instances/{w.inst_id}/models/sync", headers=w.alice.headers)
    assert r.status_code == 200, r.text
    got = (await _get(client, w)).json()
    assert got == [
        {
            "model_id": w.P,
            "model": "res.partner",
            "is_available": False,
            "is_allowed": True,
            "rights": ["read"],
        }
    ]


async def test_revoked_key(client, world):
    w = world
    await _put(client, w, [row(w.P, "read")])
    r = await client.delete(
        f"/instances/{w.inst_id}/apps/{w.a1_id}/api-keys/{w.k1}", headers=w.alice.headers
    )
    assert r.status_code == 204, r.text
    assert (await _get(client, w)).status_code == 200
    r = await _put(client, w, [])
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "Rights of a revoked key cannot be changed"


async def test_access(client, world):
    w = world
    assert (await _get(client, w, w.bob)).status_code == 200
    assert (await _put(client, w, [row(w.P, "read")], w.bob)).status_code == 200
    k2_url = f"/instances/{w.inst_id}/apps/{w.a1_id + 1}/api-keys/{w.k2}/permissions"
    assert (await client.get(k2_url, headers=w.bob.headers)).status_code == 404
    assert (await _get(client, w, w.stranger)).status_code == 404
    wrong = f"/instances/{w.inst_id}/apps/{w.a1_id}/api-keys/{w.k2}/permissions"
    r = await client.get(wrong, headers=w.alice.headers)
    assert r.status_code == 404
    assert r.json()["detail"] == "API key not found"


async def test_unknown_right_rejected(client, world):
    r = await _put(client, world, [row(world.P, "delete")])
    assert r.status_code == 422, r.text


async def _create_key(client, w: World, app_id: int, body: dict):
    return await client.post(
        f"/instances/{w.inst_id}/apps/{app_id}/api-keys", json=body, headers=w.alice.headers
    )


async def _list_keys(client, w: World, app_id: int) -> list[dict]:
    r = await client.get(
        f"/instances/{w.inst_id}/apps/{app_id}/api-keys", headers=w.alice.headers
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_copy_rights_at_creation(client, world):
    w = world
    await _put(client, w, [row(w.P, "read")])
    r = await client.patch(
        f"/instances/{w.inst_id}/models/allowed",
        json={"model_ids": [w.P], "allowed": False},
        headers=w.alice.headers,
    )
    assert r.status_code == 200, r.text

    r = await _create_key(client, w, w.a1_id, {"copy_permissions_from": w.k1})
    assert r.status_code == 201, r.text
    new_url = (
        f"/instances/{w.inst_id}/apps/{w.a1_id}/api-keys/{r.json()['id']}/permissions"
    )
    got = await client.get(new_url, headers=w.alice.headers)
    assert got.status_code == 200, got.text
    entries = {e["model"]: e for e in got.json()}
    assert entries["res.partner"]["rights"] == ["read"]
    assert entries["res.partner"]["is_allowed"] is False


async def test_copy_from_revoked_key(client, world):
    w = world
    await _put(client, w, [row(w.P, "read")])
    r = await client.delete(
        f"/instances/{w.inst_id}/apps/{w.a1_id}/api-keys/{w.k1}", headers=w.alice.headers
    )
    assert r.status_code == 204, r.text
    r = await _create_key(client, w, w.a1_id, {"copy_permissions_from": w.k1})
    assert r.status_code == 201, r.text
    new_url = (
        f"/instances/{w.inst_id}/apps/{w.a1_id}/api-keys/{r.json()['id']}/permissions"
    )
    got = await client.get(new_url, headers=w.alice.headers)
    assert got.status_code == 200, got.text
    assert [(e["model"], e["rights"]) for e in got.json()] == [("res.partner", ["read"])]


async def test_copy_from_other_app_creates_nothing(client, world):
    w = world
    before = await _list_keys(client, w, w.a1_id)
    r = await _create_key(client, w, w.a1_id, {"copy_permissions_from": w.k2})
    assert r.status_code == 422, r.text
    assert r.json()["invalid_fields"][0]["field"] == "copy_permissions_from"
    assert (
        r.json()["invalid_fields"][0]["message"]
        == "Rights can only be copied from another key of the same app"
    )
    assert await _list_keys(client, w, w.a1_id) == before
