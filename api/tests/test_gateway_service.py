"""Call authorization: the spec's checks in order, then the Odoo call."""

from dataclasses import dataclass

import pytest
from sqlalchemy import text

import main
from adapters.sqlalchemy.catalogue import SqlCatalogueRepository
from adapters.sqlalchemy.instance import SqlAppRepository, SqlInstanceRepository
from adapters.sqlalchemy.api_key import SqlApiKeyRepository
from adapters.sqlalchemy.permission import SqlPermissionRepository
from domain.errors import AppDisabled, GatewayDenied, InvalidApiKey
from domain.odoo import OdooModelInfo
from services.api_key import AppAuthService
from services.gateway import GatewayService

P = OdooModelInfo("res.partner", "Contact")
S = OdooModelInfo("sale.order", "Sale Order")
U = OdooModelInfo("crm.lead", "Lead")


@dataclass
class World:
    inst_id: int
    app_id: int
    key_id: int
    raw_key: str
    headers: dict
    ids: dict[str, int]


@pytest.fixture
async def world(client, make_user, make_instance, make_app, fake_odoo) -> World:
    alice = await make_user("alice")
    fake_odoo.models = [P, S, U]
    inst = await make_instance(alice)
    base = f"/instances/{inst['id']}"
    r = await client.get(f"{base}/models", headers=alice.headers)
    ids = {e["model"]: e["id"] for e in r.json()}
    r = await client.patch(
        f"{base}/models/allowed",
        json={"model_ids": [ids["res.partner"], ids["crm.lead"]], "allowed": True},
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    app = await make_app(alice, inst["id"], "a1")
    r = await client.post(f"{base}/apps/{app['id']}/api-keys", headers=alice.headers)
    assert r.status_code == 201, r.text
    key = r.json()
    r = await client.put(
        f"{base}/apps/{app['id']}/api-keys/{key['id']}/permissions",
        json=[
            {"model_id": ids["res.partner"], "rights": ["read"]},
            {"model_id": ids["crm.lead"], "rights": ["read"]},
        ],
        headers=alice.headers,
    )
    assert r.status_code == 200, r.text
    # U becomes unavailable: a sync without it, after it was allowed.
    fake_odoo.models = [P, S]
    r = await client.post(f"{base}/models/sync", headers=alice.headers)
    assert r.status_code == 200, r.text
    return World(inst["id"], app["id"], key["id"], key["key"], alice.headers, ids)


def _services(session, fake_odoo):
    apps = SqlAppRepository(session)
    auth = AppAuthService(apps, SqlApiKeyRepository(session))
    gateway = GatewayService(
        SqlInstanceRepository(session),
        SqlCatalogueRepository(session),
        SqlPermissionRepository(session),
        fake_odoo,
    )
    return auth, gateway


async def _disable(client, w: World) -> None:
    r = await client.patch(
        f"/instances/{w.inst_id}/apps/{w.app_id}",
        json={"is_active": False},
        headers=w.headers,
    )
    assert r.status_code == 200, r.text


async def _refusals(client, w, fake_odoo) -> list[tuple[str, str, type, str | None]]:
    """The six refusals, each as (model, method, error type, message)."""
    cases = [
        ("res.partner", "search_read", AppDisabled, None),
        ("x.y", "search_read", GatewayDenied, "Model x.y is not available through the middleware"),
        ("crm.lead", "search_read", GatewayDenied, "Model crm.lead is not available through the middleware"),
        ("sale.order", "search_read", GatewayDenied, "Model sale.order is not enabled for apps on this instance"),
        ("res.partner", "action_confirm", GatewayDenied, "Method action_confirm is not allowed through the middleware"),
        ("res.partner", "write", GatewayDenied, "API key lacks the 'write' right on model res.partner"),
    ]
    return cases


async def test_authorize_order(client, world, fake_odoo):
    w = world
    cases = await _refusals(client, w, fake_odoo)
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        for model, method, error, message in cases[1:]:
            with pytest.raises(error) as exc:
                await gateway.authorize(caller, model, method)
            assert exc.value.message == message
    # Check 1 comes first: with the app disabled, even a valid call is refused.
    await _disable(client, w)
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        for model, method, _, _ in cases:
            with pytest.raises(AppDisabled):
                await gateway.authorize(caller, model, method)


async def test_authorize_allows_and_returns_instance(client, world, fake_odoo):
    w = world
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        instance = await gateway.authorize(caller, "res.partner", "search_read")
    assert instance.id == w.inst_id


async def test_authorized_call_reaches_odoo(client, world, fake_odoo):
    w = world
    fake_odoo.call_result = [{"id": 1}]
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        result = await gateway.call(
            caller, "res.partner", "search_read", None, {"domain": []}, None
        )
    assert result == [{"id": 1}]
    assert fake_odoo.calls == [("res.partner", "search_read", None, {"domain": []}, None)]


async def test_odoo_error_propagates(client, world, fake_odoo):
    from domain.errors import OdooError

    w = world
    fake_odoo.call_error = OdooError("boom")
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        with pytest.raises(OdooError):
            await gateway.call(caller, "res.partner", "search", None, {}, None)


async def test_refused_call_never_reaches_odoo(client, world, fake_odoo):
    w = world
    cases = await _refusals(client, w, fake_odoo)
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        for model, method, _, _ in cases[1:]:
            with pytest.raises(GatewayDenied):
                await gateway.call(caller, model, method, None, {}, None)
    await _disable(client, w)
    async with main.app.state.session_factory() as session:
        auth, gateway = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        with pytest.raises(AppDisabled):
            await gateway.call(caller, "res.partner", "search_read", None, {}, None)
    assert fake_odoo.calls == []


async def test_resolve_keeps_disabled_app(client, world, fake_odoo):
    w = world
    await _disable(client, w)
    async with main.app.state.session_factory() as session:
        auth, _ = _services(session, fake_odoo)
        caller = await auth.resolve(w.raw_key)
        assert caller.app.id == w.app_id and caller.app.is_active is False
        assert caller.key.id == w.key_id
        with pytest.raises(AppDisabled):
            await auth.authenticate(w.raw_key)


async def test_resolve_refuses_revoked_and_expired_keys(client, world, fake_odoo):
    w = world
    async with main.app.state.session_factory() as session:
        await session.execute(
            text("UPDATE api_keys SET expires_at = now() - interval '1 hour' WHERE id = :k"),
            {"k": w.key_id},
        )
        await session.commit()
        auth, _ = _services(session, fake_odoo)
        with pytest.raises(InvalidApiKey):
            await auth.resolve(w.raw_key)
        with pytest.raises(InvalidApiKey):
            await auth.authenticate(w.raw_key)
        await session.execute(
            text("UPDATE api_keys SET expires_at = NULL, revoked_at = now() WHERE id = :k"),
            {"k": w.key_id},
        )
        await session.commit()
        with pytest.raises(InvalidApiKey):
            await auth.resolve(w.raw_key)
        with pytest.raises(InvalidApiKey):
            await auth.authenticate(w.raw_key)
        with pytest.raises(InvalidApiKey):
            await auth.resolve("apk_unknown")
