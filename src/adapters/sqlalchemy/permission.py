import logging

from fastapi import Depends
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.api_key import ApiKeyModel
from adapters.sqlalchemy.models.catalogue import CatalogueEntryModel
from adapters.sqlalchemy.models.permission import api_key_permissions
from domain.errors import ApiKeyNotFound
from domain.permission import (
    RIGHT_PREFIX,
    KeyPermission,
    PermissionRepository,
    ReplaceScope,
    Right,
    right_from_stored,
    stored_method,
)

from .base import SqlBaseRepository
from .catalogue import SqlCatalogueRepository

_logger = logging.getLogger(__name__)


class SqlPermissionRepository(SqlBaseRepository):
    async def list_for_key(self, key_id: int) -> list[KeyPermission]:
        rows = await self.db_session.execute(
            select(
                CatalogueEntryModel.id,
                CatalogueEntryModel.model,
                CatalogueEntryModel.is_available,
                CatalogueEntryModel.is_allowed,
                api_key_permissions.c.method,
            )
            .join(
                api_key_permissions,
                api_key_permissions.c.instance_model_id == CatalogueEntryModel.id,
            )
            .where(
                api_key_permissions.c.api_key_id == key_id,
                api_key_permissions.c.method.startswith(RIGHT_PREFIX),
            )
            .order_by(CatalogueEntryModel.model)
        )
        by_model: dict[int, KeyPermission] = {}
        unknown: list[str] = []
        for entry_id, model, is_available, is_allowed, method in rows:
            right = right_from_stored(method)
            if right is None:
                unknown.append(f"{model}:{method}")
                continue
            permission = by_model.setdefault(
                entry_id, KeyPermission(entry_id, model, is_available, is_allowed, [])
            )
            permission.rights.append(right)
        if unknown:
            _logger.warning(
                "API key %s has stored rights with an unknown name, skipped: %s",
                key_id,
                ", ".join(unknown),
            )
        order = list(Right)
        for permission in by_model.values():
            permission.rights.sort(key=order.index)
        return list(by_model.values())

    async def has_right(self, key_id: int, entry_id: int, right: Right) -> bool:
        found = await self.db_session.scalar(
            select(api_key_permissions.c.api_key_id).where(
                api_key_permissions.c.api_key_id == key_id,
                api_key_permissions.c.instance_model_id == entry_id,
                api_key_permissions.c.method == stored_method(right),
            )
        )
        return found is not None

    async def lock_for_replace(self, key_id: int, instance_id: int) -> ReplaceScope:
        # Columns, not entities: an ApiKeyModel already loaded by this session
        # would keep its stale revoked_at (identity map).
        row = (
            await self.db_session.execute(
                select(ApiKeyModel.revoked_at)
                .where(ApiKeyModel.id == key_id)
                .with_for_update()
            )
        ).first()
        if row is None:  # the key vanished between the lookup and the lock
            raise ApiKeyNotFound()
        revoked_at = row[0]
        # FOR SHARE blocks a concurrent allow/withdraw, sync or manual delete of
        # the entries until the replace commits. Locked in id order, and
        # refreshed over whatever this session already loaded.
        entries = await self.db_session.scalars(
            select(CatalogueEntryModel)
            .where(CatalogueEntryModel.instance_id == instance_id)
            .order_by(CatalogueEntryModel.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        return ReplaceScope(
            revoked=revoked_at is not None,
            entries=[SqlCatalogueRepository._to_domain(entry) for entry in entries],
        )

    async def replace_allowed(
        self, key_id: int, allowed_ids: set[int], grants: dict[int, set[Right]]
    ) -> None:
        if allowed_ids:
            await self.db_session.execute(
                delete(api_key_permissions).where(
                    api_key_permissions.c.api_key_id == key_id,
                    api_key_permissions.c.method.startswith(RIGHT_PREFIX),
                    api_key_permissions.c.instance_model_id.in_(allowed_ids),
                )
            )
        values = [
            {
                "api_key_id": key_id,
                "instance_model_id": entry_id,
                "method": stored_method(right),
            }
            for entry_id, rights in grants.items()
            for right in rights
        ]
        if values:
            await self.db_session.execute(insert(api_key_permissions), values)
        await self.db_session.commit()

    async def release(self) -> None:
        await self.db_session.rollback()


def get_permission_repository(
    session: AsyncSession = Depends(get_session),
) -> PermissionRepository:
    return SqlPermissionRepository(session)
