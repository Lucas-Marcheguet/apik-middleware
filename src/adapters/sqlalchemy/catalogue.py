from datetime import datetime

from fastapi import Depends
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.catalogue import CatalogueEntryModel
from adapters.sqlalchemy.models.instance import InstanceModel
from adapters.sqlalchemy.models.permission import api_key_permissions
from domain.catalogue import (
    CatalogueEntry,
    CatalogueRepository,
    ModelSource,
    SyncResult,
)
from domain.errors import CatalogueModelExists, UnknownModels
from domain.odoo import OdooModelInfo

from .base import UNIQUE_VIOLATION, SqlBaseRepository, violation


class SqlCatalogueRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: CatalogueEntryModel) -> CatalogueEntry:
        return CatalogueEntry(
            id=model.id,
            instance_id=model.instance_id,
            model=model.model,
            name=model.name,
            source=ModelSource(model.source),
            is_available=model.is_available,
            is_allowed=model.is_allowed,
        )

    async def list_entries(self, instance_id: int) -> list[CatalogueEntry]:
        models = await self.db_session.scalars(
            select(CatalogueEntryModel)
            .where(CatalogueEntryModel.instance_id == instance_id)
            .order_by(CatalogueEntryModel.model)
        )
        return [self._to_domain(model) for model in models]

    async def get(self, instance_id: int, entry_id: int) -> CatalogueEntry | None:
        model = await self.get_model(instance_id, entry_id)
        return self._to_domain(model) if model else None

    async def get_by_model(self, instance_id: int, model: str) -> CatalogueEntry | None:
        entry = await self.db_session.scalar(
            select(CatalogueEntryModel).where(
                CatalogueEntryModel.instance_id == instance_id,
                CatalogueEntryModel.model == model,
            )
        )
        return self._to_domain(entry) if entry else None

    async def get_model(
        self, instance_id: int, entry_id: int
    ) -> CatalogueEntryModel | None:
        return await self.db_session.scalar(
            select(CatalogueEntryModel).where(
                CatalogueEntryModel.instance_id == instance_id,
                CatalogueEntryModel.id == entry_id,
            )
        )

    @staticmethod
    def _allowed_lock_query(instance_id: int, entry_ids: set[int] | list[int]):
        # FOR NO KEY UPDATE (key_share): conflicts with another writer and with
        # FOR SHARE (a rights replace), but not with the FOR KEY SHARE an FK
        # insert takes, so key creation that copies rights cannot deadlock.
        return (
            select(CatalogueEntryModel.id)
            .where(
                CatalogueEntryModel.instance_id == instance_id,
                CatalogueEntryModel.id.in_(entry_ids),
            )
            .order_by(CatalogueEntryModel.id)
            .with_for_update(key_share=True)
        )

    async def set_allowed(
        self, instance_id: int, entry_ids: list[int], allowed: bool
    ) -> int:
        wanted = set(entry_ids)
        # Rows locked in id order, as a rights replace share-locks them: the
        # UPDATE alone would lock in scan order and could deadlock with it.
        found = set(
            await self.db_session.scalars(
                self._allowed_lock_query(instance_id, wanted)
            )
        )
        if missing := wanted - found:
            await self.db_session.rollback()  # release the row locks
            raise UnknownModels("model_ids", list(missing))
        result = await self.db_session.execute(
            update(CatalogueEntryModel)
            .where(
                CatalogueEntryModel.instance_id == instance_id,
                CatalogueEntryModel.id.in_(wanted),
            )
            .values(is_allowed=allowed)
        )
        await self.db_session.commit()
        return result.rowcount

    async def key_counts(self, instance_id: int) -> dict[int, int]:
        rows = await self.db_session.execute(
            select(
                api_key_permissions.c.instance_model_id,
                func.count(func.distinct(api_key_permissions.c.api_key_id)),
            )
            .join(
                CatalogueEntryModel,
                CatalogueEntryModel.id == api_key_permissions.c.instance_model_id,
            )
            .where(CatalogueEntryModel.instance_id == instance_id)
            .group_by(api_key_permissions.c.instance_model_id)
        )
        return {entry_id: count for entry_id, count in rows}

    async def add_manual(
        self, instance_id: int, model: str, name: str | None
    ) -> CatalogueEntry:
        entry = CatalogueEntryModel(
            instance_id=instance_id,
            model=model,
            name=name,
            source=ModelSource.MANUAL.value,
            is_available=True,
        )
        self.db_session.add(entry)
        try:
            await self.db_session.commit()
        except IntegrityError as exc:
            await self.db_session.rollback()
            if violation(exc) == (UNIQUE_VIOLATION, "uq_instance_models_instance_id"):
                raise CatalogueModelExists() from exc
            raise
        return self._to_domain(entry)

    async def delete_manual(self, instance_id: int, entry_id: int) -> bool:
        # The source is checked by the DELETE itself: a concurrent sync that
        # turns the entry into a synced one cannot have it deleted.
        result = await self.db_session.execute(
            delete(CatalogueEntryModel).where(
                CatalogueEntryModel.instance_id == instance_id,
                CatalogueEntryModel.id == entry_id,
                CatalogueEntryModel.source == ModelSource.MANUAL.value,
            )
        )
        await self.db_session.commit()
        return result.rowcount > 0

    async def apply_sync(
        self, instance_id: int, models: list[OdooModelInfo], synced_at: datetime
    ) -> SyncResult:
        # The instance row lock serialises concurrent syncs: the second one
        # waits, then sees the first one's entries (READ COMMITTED) instead of
        # inserting the same models twice.
        await self.db_session.execute(
            select(InstanceModel.id)
            .where(InstanceModel.id == instance_id)
            .with_for_update()
        )
        existing = {
            entry.model: entry
            for entry in await self.db_session.scalars(
                select(CatalogueEntryModel).where(
                    CatalogueEntryModel.instance_id == instance_id
                )
            )
        }
        incoming = {info.model: info for info in models}  # last wins

        added = updated = unavailable = 0
        for info in incoming.values():
            name = info.name or None
            entry = existing.get(info.model)
            if entry is None:
                self.db_session.add(
                    CatalogueEntryModel(
                        instance_id=instance_id,
                        model=info.model,
                        name=name,
                        source=ModelSource.SYNC.value,
                        is_available=True,
                    )
                )
                added += 1
                continue
            if (
                entry.name != name
                or entry.source != ModelSource.SYNC.value
                or not entry.is_available
            ):
                entry.name = name
                entry.source = ModelSource.SYNC.value
                entry.is_available = True
                updated += 1
        for model, entry in existing.items():
            if (
                model not in incoming
                and entry.source == ModelSource.SYNC.value
                and entry.is_available
            ):
                entry.is_available = False
                unavailable += 1

        await self.db_session.execute(
            update(InstanceModel)
            .where(InstanceModel.id == instance_id)
            .values(models_synced_at=synced_at, models_sync_error=None)
        )
        await self.db_session.commit()
        return SyncResult(
            added=added,
            updated=updated,
            unavailable=unavailable,
            total=len(incoming),
            synced_at=synced_at,
        )

    async def record_sync_error(self, instance_id: int, error: str) -> None:
        await self.db_session.execute(
            update(InstanceModel)
            .where(InstanceModel.id == instance_id)
            .values(models_sync_error=error)
        )
        await self.db_session.commit()

    async def release_connection(self) -> None:
        await self.db_session.commit()


def get_catalogue_repository(
    session: AsyncSession = Depends(get_session),
) -> CatalogueRepository:
    return SqlCatalogueRepository(session)
