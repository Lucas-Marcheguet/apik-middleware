from fastapi import Depends
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.catalogue import CatalogueEntryModel
from adapters.sqlalchemy.models.permission import api_key_permissions
from domain.permission import (
    RIGHT_PREFIX,
    KeyPermission,
    PermissionRepository,
    Right,
)

from .base import SqlBaseRepository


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
        for entry_id, model, is_available, is_allowed, method in rows:
            permission = by_model.setdefault(
                entry_id, KeyPermission(entry_id, model, is_available, is_allowed, [])
            )
            permission.rights.append(Right(method.removeprefix(RIGHT_PREFIX)))
        order = list(Right)
        for permission in by_model.values():
            permission.rights.sort(key=order.index)
        return list(by_model.values())

    async def replace_allowed(
        self, key_id: int, instance_id: int, grants: dict[int, set[Right]]
    ) -> None:
        allowed_entries = select(CatalogueEntryModel.id).where(
            CatalogueEntryModel.instance_id == instance_id,
            CatalogueEntryModel.is_allowed.is_(True),
        )
        await self.db_session.execute(
            delete(api_key_permissions).where(
                api_key_permissions.c.api_key_id == key_id,
                api_key_permissions.c.method.startswith(RIGHT_PREFIX),
                api_key_permissions.c.instance_model_id.in_(allowed_entries),
            )
        )
        values = [
            {
                "api_key_id": key_id,
                "instance_model_id": entry_id,
                "method": RIGHT_PREFIX + right.value,
            }
            for entry_id, rights in grants.items()
            for right in rights
        ]
        if values:
            await self.db_session.execute(insert(api_key_permissions), values)
        await self.db_session.commit()


def get_permission_repository(
    session: AsyncSession = Depends(get_session),
) -> PermissionRepository:
    return SqlPermissionRepository(session)
