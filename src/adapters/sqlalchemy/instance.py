from fastapi import Depends
from sqlalchemy import Select, delete, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.app import AppModel
from adapters.sqlalchemy.models.instance import InstanceModel, instance_users
from domain.app import App, AppChanges, AppRepository, NewApp
from domain.errors import InstanceAlreadyExists, InstanceHasApps
from domain.instance import (
    ApiType,
    Instance,
    InstanceChanges,
    InstanceRepository,
    NewInstance,
)

from .base import (
    FOREIGN_KEY_VIOLATION,
    RESTRICT_VIOLATION,
    UNIQUE_VIOLATION,
    SqlBaseRepository,
    violation,
)


def _column_values(values: dict[str, object]) -> dict[str, object]:
    # Enums are stored as their plain string value.
    return {
        key: value.value if isinstance(value, ApiType) else value
        for key, value in values.items()
    }


class SqlInstanceRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: InstanceModel) -> Instance:
        return Instance(
            id=model.id,
            name=model.name,
            odoo_db=model.odoo_db,
            url=model.url,
            api_type=ApiType(model.api_type),
            api_key=model.api_key,  # decrypted by EncryptedString
        )

    @staticmethod
    def _visible_to(user_id: int) -> Select:
        return (
            select(InstanceModel)
            .join(instance_users, instance_users.c.instance_id == InstanceModel.id)
            .where(instance_users.c.user_id == user_id)
        )

    async def _commit(self) -> None:
        """Commit, turning the unique-name violation into a domain error."""
        try:
            await self.db_session.commit()
        except IntegrityError as exc:
            await self.db_session.rollback()
            if violation(exc) == (UNIQUE_VIOLATION, "uq_instances_name"):
                raise InstanceAlreadyExists() from exc
            raise

    async def get_by_name(self, name: str) -> Instance | None:
        model = await self.get(InstanceModel, name=name)
        return self._to_domain(model) if model else None

    async def get_for_user(self, instance_id: int, user_id: int) -> Instance | None:
        model = await self.db_session.scalar(
            self._visible_to(user_id).where(InstanceModel.id == instance_id)
        )
        return self._to_domain(model) if model else None

    async def list_for_user(self, user_id: int) -> list[Instance]:
        models = await self.db_session.scalars(
            self._visible_to(user_id).order_by(InstanceModel.id)
        )
        return [self._to_domain(model) for model in models]

    async def create(self, data: NewInstance, owner_id: int) -> Instance:
        model = InstanceModel(
            **_column_values(
                {
                    "name": data.name,
                    "odoo_db": data.odoo_db,
                    "url": data.url,
                    "api_type": data.api_type,
                    "api_key": data.api_key,
                }
            )
        )
        self.db_session.add(model)
        try:
            # flush() assigns model.id, needed for the link row; both INSERTs
            # are committed together, so an instance never exists without owner.
            await self.db_session.flush()
            await self.db_session.execute(
                insert(instance_users).values(instance_id=model.id, user_id=owner_id)
            )
        except IntegrityError as exc:
            await self.db_session.rollback()
            if violation(exc) == (UNIQUE_VIOLATION, "uq_instances_name"):
                raise InstanceAlreadyExists() from exc
            raise
        await self._commit()
        return self._to_domain(model)

    async def update(self, instance_id: int, changes: InstanceChanges) -> Instance | None:
        model = await self.get(InstanceModel, id=instance_id)
        if model is None:
            return None
        for key, value in _column_values(changes.as_dict()).items():
            setattr(model, key, value)
        await self._commit()
        return self._to_domain(model)

    async def delete(self, instance_id: int) -> bool:
        # Plain DELETE: the DB applies the rules (CASCADE on instance_users,
        # RESTRICT on apps) without the ORM loading any relationship.
        try:
            result = await self.db_session.execute(
                delete(InstanceModel).where(InstanceModel.id == instance_id)
            )
            await self.db_session.commit()
        except IntegrityError as exc:
            await self.db_session.rollback()
            sqlstate, _ = violation(exc)
            if sqlstate in (RESTRICT_VIOLATION, FOREIGN_KEY_VIOLATION):
                raise InstanceHasApps() from exc
            raise
        return result.rowcount > 0


class SqlAppRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: AppModel) -> App:
        return App(
            id=model.id,
            instance_id=model.instance_id,
            name=model.name,
            is_active=model.is_active,
        )

    async def get(self, instance_id: int, app_id: int) -> App | None:
        model = await super().get(AppModel, id=app_id, instance_id=instance_id)
        return self._to_domain(model) if model else None

    async def get_by_id(self, app_id: int) -> App | None:
        model = await super().get(AppModel, id=app_id)
        return self._to_domain(model) if model else None

    async def list_for_instance(self, instance_id: int) -> list[App]:
        models = await self.db_session.scalars(
            select(AppModel)
            .where(AppModel.instance_id == instance_id)
            .order_by(AppModel.id)
        )
        return [self._to_domain(model) for model in models]

    async def create(self, instance_id: int, data: NewApp) -> App:
        model = AppModel(
            id=None, instance_id=instance_id, name=data.name, is_active=data.is_active
        )
        await super().create(model)
        return self._to_domain(model)

    async def update(self, instance_id: int, app_id: int, changes: AppChanges) -> App | None:
        model = await super().get(AppModel, id=app_id, instance_id=instance_id)
        if model is None:
            return None
        for key, value in changes.as_dict().items():
            setattr(model, key, value)
        await self.db_session.commit()
        return self._to_domain(model)

    async def delete(self, instance_id: int, app_id: int) -> bool:
        result = await self.db_session.execute(
            delete(AppModel).where(
                AppModel.id == app_id, AppModel.instance_id == instance_id
            )
        )
        await self.db_session.commit()
        return result.rowcount > 0


def get_instance_repository(
    session: AsyncSession = Depends(get_session),
) -> InstanceRepository:
    return SqlInstanceRepository(session)


def get_app_repository(session: AsyncSession = Depends(get_session)) -> AppRepository:
    return SqlAppRepository(session)
