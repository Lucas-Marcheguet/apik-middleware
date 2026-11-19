"""Catalogue repository: concurrent syncs are serialised by the instance row lock,
and only manual entries are ever deleted."""

import asyncio
import typing
from datetime import UTC, datetime

import pytest

from adapters.sqlalchemy.catalogue import SqlCatalogueRepository
from domain.catalogue import CatalogueEntry, CatalogueRepository, ModelSource
from domain.errors import CatalogueModelNotFound, SyncedModelNotDeletable
from domain.odoo import OdooModelInfo
from main import app
from services.catalogue import CatalogueService

P = OdooModelInfo("res.partner", "Contact")
S = OdooModelInfo("sale.order", "Sales Order")
C = OdooModelInfo("crm.lead", "Lead")


async def test_concurrent_syncs(make_user, make_instance):
    alice = await make_user("alice")
    instance_id = (await make_instance(alice))["id"]
    now = datetime.now(UTC)

    async def run() -> None:
        async with app.state.session_factory() as session:
            await SqlCatalogueRepository(session).apply_sync(instance_id, [P, S, C], now)

    await asyncio.gather(run(), run())

    async with app.state.session_factory() as session:
        entries = await SqlCatalogueRepository(session).list_entries(instance_id)
    assert len(entries) == 3


def test_catalogue_annotations_resolve():
    # `list[...]` must resolve to the builtin, not to a method of the class.
    for cls in (CatalogueRepository, SqlCatalogueRepository):
        for name in ("list_entries", "apply_sync"):
            typing.get_type_hints(getattr(cls, name))


async def test_delete_manual_spares_an_entry_turned_synced(make_user, make_instance):
    # The race of delete_model: a sync turns the manual entry into a synced one
    # after the caller looked at it. The DELETE itself must refuse it.
    alice = await make_user("alice")
    instance_id = (await make_instance(alice))["id"]
    async with app.state.session_factory() as session:
        repo = SqlCatalogueRepository(session)
        manual = await repo.add_manual(instance_id, "res.partner", None)
        other = await repo.add_manual(instance_id, "x_a.b", None)
        await repo.apply_sync(instance_id, [P], datetime.now(UTC))

        assert await repo.delete_manual(instance_id, manual.id) is False
        assert (await repo.get(instance_id, manual.id)).source == ModelSource.SYNC
        assert await repo.delete_manual(instance_id, other.id) is True
        assert await repo.get(instance_id, other.id) is None
        assert await repo.delete_manual(instance_id, other.id) is False


class RacingRepository:
    """delete_manual finds no manual row; `after` is what a re-read then sees."""

    def __init__(self, after: CatalogueEntry | None):
        self.after = after
        self.deleted: list[int] = []

    async def delete_manual(self, instance_id: int, entry_id: int) -> bool:
        self.deleted.append(entry_id)
        return False

    async def get(self, instance_id: int, entry_id: int) -> CatalogueEntry | None:
        return self.after


class AllowAll:
    async def admin_instance(self, user, instance_id):
        return None


def synced_entry() -> CatalogueEntry:
    return CatalogueEntry(1, 1, "res.partner", None, ModelSource.SYNC, True, False)


@pytest.mark.parametrize(
    "after, error",
    [(synced_entry(), SyncedModelNotDeletable), (None, CatalogueModelNotFound)],
)
async def test_delete_model_reports_why_nothing_was_deleted(after, error):
    repo = RacingRepository(after)
    service = CatalogueService(AllowAll(), repo, odoo=None)
    with pytest.raises(error):
        await service.delete_model(None, 1, 1)
    assert repo.deleted == [1]
