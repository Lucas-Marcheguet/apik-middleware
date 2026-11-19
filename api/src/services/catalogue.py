from datetime import UTC, datetime

from domain.access import Role
from domain.catalogue import CatalogueEntry, CatalogueRepository, SyncResult
from domain.errors import CatalogueModelNotFound, OdooCallError, OdooError, SyncedModelNotDeletable
from domain.instance import Instance
from domain.odoo import OdooClientFactory
from domain.user import User

from .access import AccessService


class CatalogueService:
    """The model catalogue of an instance. Everyone who sees the instance reads
    it; only instance admins sync it or edit it by hand."""

    def __init__(
        self,
        access: AccessService,
        catalogue: CatalogueRepository,
        odoo: OdooClientFactory,
    ):
        self.access = access
        self.catalogue = catalogue
        self.odoo = odoo

    async def list_models(
        self, user: User, instance_id: int
    ) -> list[tuple[CatalogueEntry, int | None]]:
        """Entries with their key count: an int for admins, None for members."""
        _, role = await self.access.instance(user, instance_id)
        entries = await self.catalogue.list_entries(instance_id)
        if role != Role.ADMIN:
            return [(entry, None) for entry in entries]
        counts = await self.catalogue.key_counts(instance_id)
        return [(entry, counts.get(entry.id, 0)) for entry in entries]

    async def set_allowed(
        self, user: User, instance_id: int, entry_ids: list[int], allowed: bool
    ) -> int:
        await self.access.admin_instance(user, instance_id)
        return await self.catalogue.set_allowed(instance_id, entry_ids, allowed)

    async def sync(self, user: User, instance_id: int) -> SyncResult:
        instance = await self.access.admin_instance(user, instance_id)
        return await self.run_sync(instance)

    async def run_sync(self, instance: Instance) -> SyncResult:
        """Sync without access check (callers have already authorised)."""
        # No DB connection may idle in a transaction during the Odoo call.
        await self.catalogue.release_connection()
        try:
            models = await self.odoo.for_instance(instance).list_models()
        except OdooError as exc:
            text = (
                f"{exc.name}: {exc.message}"
                if isinstance(exc, OdooCallError)
                else exc.message
            )
            await self.catalogue.record_sync_error(instance.id, text)
            raise
        return await self.catalogue.apply_sync(instance.id, models, datetime.now(UTC))

    async def add_model(
        self, user: User, instance_id: int, model: str, name: str | None
    ) -> CatalogueEntry:
        await self.access.admin_instance(user, instance_id)
        return await self.catalogue.add_manual(instance_id, model, name)

    async def delete_model(self, user: User, instance_id: int, entry_id: int) -> None:
        await self.access.admin_instance(user, instance_id)
        # One conditional DELETE (manual entries only), no check-then-delete
        # gap; the entry is only read to say why nothing was deleted.
        if await self.catalogue.delete_manual(instance_id, entry_id):
            return
        if await self.catalogue.get(instance_id, entry_id) is None:
            raise CatalogueModelNotFound()
        raise SyncedModelNotDeletable()
