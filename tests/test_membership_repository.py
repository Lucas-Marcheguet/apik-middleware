"""Membership rules at the repository level (admins and app members)."""

import asyncio

import pytest
from sqlalchemy import delete, select

from adapters.sqlalchemy.instance import SqlAppRepository, SqlInstanceRepository
from adapters.sqlalchemy.models.instance import InstanceModel, instance_users
from domain.access import Role
from domain.errors import LastInstanceAdmin
from main import app as fastapi_app


@pytest.fixture
async def session():
    async with fastapi_app.state.session_factory() as s:
        yield s


@pytest.fixture
async def setup(make_user, make_instance, make_app):
    """Alice owns an instance with one app; Bob and Carol have no link yet."""
    alice, bob, carol = (
        await make_user("alice"),
        await make_user("bob"),
        await make_user("carol"),
    )
    inst = await make_instance(alice)
    app = await make_app(alice, inst["id"])
    return alice, bob, carol, inst["id"], app["id"]


async def test_get_visible_roles(session, setup):
    alice, bob, carol, instance_id, app_id = setup
    instances, apps = SqlInstanceRepository(session), SqlAppRepository(session)
    assert await apps.add_member(app_id, bob.id) is True

    admin_view = await instances.get_visible(instance_id, alice.id)
    member_view = await instances.get_visible(instance_id, bob.id)
    assert admin_view is not None and admin_view[1] == Role.ADMIN
    assert member_view is not None and member_view[1] == Role.MEMBER
    assert member_view[0].id == instance_id
    assert await instances.get_visible(instance_id, carol.id) is None


async def test_admin_who_is_also_member_is_admin(session, setup):
    alice, _, _, instance_id, app_id = setup
    instances, apps = SqlInstanceRepository(session), SqlAppRepository(session)
    await apps.add_member(app_id, alice.id)

    view = await instances.get_visible(instance_id, alice.id)
    assert view is not None and view[1] == Role.ADMIN
    listed = await instances.list_visible(alice.id)
    assert [(i.id, role) for i, role in listed] == [(instance_id, Role.ADMIN)]


async def test_member_of_two_apps_lists_instance_once(session, setup, make_app, client):
    alice, bob, _, instance_id, app_id = setup
    other = await make_app(alice, instance_id, name="other")
    apps = SqlAppRepository(session)
    await apps.add_member(app_id, bob.id)
    await apps.add_member(other["id"], bob.id)

    listed = await SqlInstanceRepository(session).list_visible(bob.id)
    assert [(i.id, role) for i, role in listed] == [(instance_id, Role.MEMBER)]
    member_apps = await apps.list_for_member(instance_id, bob.id)
    assert sorted(a.id for a in member_apps) == sorted([app_id, other["id"]])


async def test_add_admin_twice_returns_false(session, setup):
    _, bob, _, instance_id, _ = setup
    instances = SqlInstanceRepository(session)
    assert await instances.add_admin(instance_id, bob.id) is True
    assert await instances.add_admin(instance_id, bob.id) is False
    admins = await instances.list_admins(instance_id)
    assert [u.username for u in admins] == ["alice", "bob"]


async def test_add_member_twice_returns_false(session, setup):
    _, bob, _, _, app_id = setup
    apps = SqlAppRepository(session)
    assert await apps.add_member(app_id, bob.id) is True
    assert await apps.add_member(app_id, bob.id) is False
    assert await apps.is_member(app_id, bob.id) is True
    assert [u.username for u in await apps.list_members(app_id)] == ["bob"]


async def test_remove_member(session, setup):
    _, bob, _, _, app_id = setup
    apps = SqlAppRepository(session)
    await apps.add_member(app_id, bob.id)
    assert await apps.remove_member(app_id, bob.id) is True
    assert await apps.remove_member(app_id, bob.id) is False
    assert await apps.is_member(app_id, bob.id) is False


async def test_remove_admin_who_is_not_admin_returns_false(session, setup):
    _, bob, _, instance_id, _ = setup
    assert await SqlInstanceRepository(session).remove_admin(instance_id, bob.id) is False


async def test_remove_last_admin_raises(session, setup):
    alice, _, _, instance_id, _ = setup
    with pytest.raises(LastInstanceAdmin):
        await SqlInstanceRepository(session).remove_admin(instance_id, alice.id)


async def test_concurrent_admin_removals_keep_one_admin(setup):
    """Deterministic race: session 1 plays an admin removal in progress (it holds
    the instance row lock and has deleted Alice, not yet committed). A removal
    of Bob started meanwhile must wait for it, then see Bob is the last admin."""
    alice, bob, _, instance_id, _ = setup
    factory = fastapi_app.state.session_factory
    async with factory() as s:
        await SqlInstanceRepository(s).add_admin(instance_id, bob.id)

    async with factory() as s1, factory() as s2:
        await s1.execute(
            select(InstanceModel.id).where(InstanceModel.id == instance_id).with_for_update()
        )
        await s1.execute(
            delete(instance_users).where(
                instance_users.c.instance_id == instance_id,
                instance_users.c.user_id == alice.id,
            )
        )
        removal = asyncio.create_task(
            SqlInstanceRepository(s2).remove_admin(instance_id, bob.id)
        )
        await asyncio.sleep(0.3)
        assert not removal.done(), "remove_admin did not wait for the instance lock"
        await s1.commit()
        with pytest.raises(LastInstanceAdmin):
            await removal

    async with factory() as s:
        admins = await SqlInstanceRepository(s).list_admins(instance_id)
    assert [u.username for u in admins] == ["bob"]


async def test_member_rows_cascade_on_app_delete(session, setup):
    _, bob, _, instance_id, app_id = setup
    instances, apps = SqlInstanceRepository(session), SqlAppRepository(session)
    await apps.add_member(app_id, bob.id)
    assert await apps.delete(instance_id, app_id) is True
    assert await instances.get_visible(instance_id, bob.id) is None
