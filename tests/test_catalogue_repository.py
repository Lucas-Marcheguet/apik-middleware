"""Catalogue repository: concurrent syncs are serialised by the instance row lock."""

import asyncio
import typing
from datetime import UTC, datetime

from adapters.sqlalchemy.catalogue import SqlCatalogueRepository
from domain.catalogue import CatalogueRepository
from domain.odoo import OdooModelInfo
from main import app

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
