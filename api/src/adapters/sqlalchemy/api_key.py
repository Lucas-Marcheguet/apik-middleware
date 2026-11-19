from datetime import datetime

from fastapi import Depends
from sqlalchemy import insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.api_key import ApiKeyModel
from adapters.sqlalchemy.models.permission import api_key_permissions
from domain.api_key import ApiKey, ApiKeyRepository

from .base import SqlBaseRepository


class SqlApiKeyRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: ApiKeyModel) -> ApiKey:
        return ApiKey(
            id=model.id,
            app_id=model.app_id,
            prefix=model.prefix,
            created_at=model.created_at,
            expires_at=model.expires_at,
            revoked_at=model.revoked_at,
        )

    async def get_by_hash(self, key_hash: str) -> ApiKey | None:
        model = await SqlBaseRepository.get(self, ApiKeyModel, key_hash=key_hash)
        return self._to_domain(model) if model else None

    async def get(self, app_id: int, key_id: int) -> ApiKey | None:
        model = await SqlBaseRepository.get(self, ApiKeyModel, id=key_id, app_id=app_id)
        return self._to_domain(model) if model else None

    async def list_for_app(self, app_id: int) -> list[ApiKey]:
        models = await self.db_session.scalars(
            select(ApiKeyModel)
            .where(ApiKeyModel.app_id == app_id)
            .order_by(ApiKeyModel.id)
        )
        return [self._to_domain(model) for model in models]

    async def create(
        self,
        app_id: int,
        key_hash: str,
        prefix: str,
        created_at: datetime,
        expires_at: datetime | None,
        copy_permissions_from: int | None = None,
    ) -> ApiKey:
        model = ApiKeyModel(
            id=None,
            app_id=app_id,
            key_hash=key_hash,
            prefix=prefix,
            created_at=created_at,
            expires_at=expires_at,
        )
        self.db_session.add(model)
        await self.db_session.flush()  # assigns the id
        if copy_permissions_from is not None:
            # Every row, active or not: the copy is exact (spec 5.3).
            await self.db_session.execute(
                insert(api_key_permissions).from_select(
                    ["api_key_id", "instance_model_id", "method"],
                    select(
                        literal(model.id),
                        api_key_permissions.c.instance_model_id,
                        api_key_permissions.c.method,
                    ).where(api_key_permissions.c.api_key_id == copy_permissions_from),
                )
            )
        await self.db_session.commit()  # key and rights together
        await self.db_session.refresh(model)
        return self._to_domain(model)

    async def revoke(self, app_id: int, key_id: int, at: datetime) -> ApiKey | None:
        model = await SqlBaseRepository.get(self, ApiKeyModel, id=key_id, app_id=app_id)
        if model is None:
            return None
        if model.revoked_at is None:  # keep the first revocation date
            model.revoked_at = at
            await self.db_session.commit()
        return self._to_domain(model)


def get_api_key_repository(
    session: AsyncSession = Depends(get_session),
) -> ApiKeyRepository:
    return SqlApiKeyRepository(session)
