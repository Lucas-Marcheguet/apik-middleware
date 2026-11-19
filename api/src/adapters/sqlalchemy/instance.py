from datetime import datetime

from fastapi import Depends
from sqlalchemy import Select, delete, exists, insert, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.app import AppModel, app_users
from adapters.sqlalchemy.models.instance import InstanceModel, instance_users
from adapters.sqlalchemy.models.user import UserModel
from adapters.sqlalchemy.user import SqlUserRepository
from domain.access import Role
from domain.app import App, AppChanges, AppRepository, NewApp
from domain.errors import InstanceAlreadyExists, InstanceHasApps, LastInstanceAdmin
from domain.instance import (
    ApiType,
    Instance,
    InstanceChanges,
    InstanceRepository,
    NewInstance,
)
from domain.user import User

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
            odoo_login=model.odoo_login,
            models_synced_at=model.models_synced_at,
            models_sync_error=model.models_sync_error,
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
        model = await super().get(InstanceModel, name=name)
        return self._to_domain(model) if model else None

    async def get(self, instance_id: int) -> Instance | None:  # type: ignore[override]
        # Narrows the base `get(model, **filters)`: that one is reached with super().
        model = await super().get(InstanceModel, id=instance_id)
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
                    "odoo_login": data.odoo_login,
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
        model = await super().get(InstanceModel, id=instance_id)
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

    # ------------------------------------------------------------ visibility

    @staticmethod
    def _role_query(user_id: int) -> Select:
        """Instances visible to the user, with an `is_admin` column.

        Admin: linked in instance_users. Member: in app_users for one of the
        instance's apps. Both EXISTS are correlated to the outer instance row,
        so each instance comes back once whatever the number of apps.
        """
        is_admin = (
            exists()
            .where(
                instance_users.c.instance_id == InstanceModel.id,
                instance_users.c.user_id == user_id,
            )
            .correlate(InstanceModel)
        )
        is_member = (
            exists()
            .where(
                AppModel.instance_id == InstanceModel.id,
                app_users.c.app_id == AppModel.id,
                app_users.c.user_id == user_id,
            )
            .correlate(InstanceModel)
        )
        return select(InstanceModel, is_admin.label("is_admin")).where(
            or_(is_admin, is_member)
        )

    def _with_role(self, row) -> tuple[Instance, Role]:
        model, is_admin = row
        return self._to_domain(model), Role.ADMIN if is_admin else Role.MEMBER

    async def get_visible(
        self, instance_id: int, user_id: int
    ) -> tuple[Instance, Role] | None:
        result = await self.db_session.execute(
            self._role_query(user_id).where(InstanceModel.id == instance_id)
        )
        row = result.first()
        return self._with_role(row) if row else None

    async def list_visible(self, user_id: int) -> list[tuple[Instance, Role]]:
        result = await self.db_session.execute(
            self._role_query(user_id).order_by(InstanceModel.id)
        )
        return [self._with_role(row) for row in result]

    # ---------------------------------------------------------------- admins

    async def list_admins(self, instance_id: int) -> list[User]:
        models = await self.db_session.scalars(
            select(UserModel)
            .join(instance_users, instance_users.c.user_id == UserModel.id)
            .where(instance_users.c.instance_id == instance_id)
            .order_by(UserModel.id)
        )
        return [SqlUserRepository._to_domain(model) for model in models]

    async def add_admin(self, instance_id: int, user_id: int) -> bool:
        # RETURNING, not rowcount: psycopg reports -1 for INSERT ... ON CONFLICT.
        inserted = await self.db_session.scalar(
            pg_insert(instance_users)
            .values(instance_id=instance_id, user_id=user_id)
            .on_conflict_do_nothing()
            .returning(instance_users.c.user_id)
        )
        await self.db_session.commit()
        return inserted is not None

    async def remove_admin(self, instance_id: int, user_id: int) -> bool:
        # The instance row lock serialises concurrent removals: the second one
        # waits, then counts the admins left by the first (READ COMMITTED), so
        # two admins removing each other can never leave zero admins.
        await self.db_session.execute(
            select(InstanceModel.id)
            .where(InstanceModel.id == instance_id)
            .with_for_update()
        )
        admin_ids = (
            await self.db_session.scalars(
                select(instance_users.c.user_id).where(
                    instance_users.c.instance_id == instance_id
                )
            )
        ).all()
        if user_id not in admin_ids:
            await self.db_session.rollback()  # release the lock
            return False
        if len(admin_ids) == 1:
            await self.db_session.rollback()
            raise LastInstanceAdmin()
        await self.db_session.execute(
            delete(instance_users).where(
                instance_users.c.instance_id == instance_id,
                instance_users.c.user_id == user_id,
            )
        )
        await self.db_session.commit()
        return True


class SqlAppRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: AppModel) -> App:
        return App(
            id=model.id,
            instance_id=model.instance_id,
            name=model.name,
            is_active=model.is_active,
            uuid=model.uuid,
            debug_until=model.debug_until,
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

    async def set_debug_until(
        self, instance_id: int, app_id: int, until: datetime | None
    ) -> App | None:
        model = await super().get(AppModel, id=app_id, instance_id=instance_id)
        if model is None:
            return None
        model.debug_until = until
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

    # --------------------------------------------------------------- members

    async def list_visible(self, user_id: int) -> list[App]:
        # Two correlated EXISTS rather than joins: an app matching both (admin
        # who is also a member) still comes back once.
        is_admin = exists().where(
            instance_users.c.instance_id == AppModel.instance_id,
            instance_users.c.user_id == user_id,
        )
        is_member = exists().where(
            app_users.c.app_id == AppModel.id, app_users.c.user_id == user_id
        )
        models = await self.db_session.scalars(
            select(AppModel)
            .where(or_(is_admin, is_member))
            .order_by(AppModel.instance_id, AppModel.name, AppModel.id)
        )
        return [self._to_domain(model) for model in models]

    async def list_for_member(self, instance_id: int, user_id: int) -> list[App]:
        models = await self.db_session.scalars(
            select(AppModel)
            .join(app_users, app_users.c.app_id == AppModel.id)
            .where(AppModel.instance_id == instance_id, app_users.c.user_id == user_id)
            .order_by(AppModel.id)
        )
        return [self._to_domain(model) for model in models]

    async def is_member(self, app_id: int, user_id: int) -> bool:
        return bool(
            await self.db_session.scalar(
                select(
                    exists().where(
                        app_users.c.app_id == app_id, app_users.c.user_id == user_id
                    )
                )
            )
        )

    async def list_members(self, app_id: int) -> list[User]:
        models = await self.db_session.scalars(
            select(UserModel)
            .join(app_users, app_users.c.user_id == UserModel.id)
            .where(app_users.c.app_id == app_id)
            .order_by(UserModel.id)
        )
        return [SqlUserRepository._to_domain(model) for model in models]

    async def add_member(self, app_id: int, user_id: int) -> bool:
        # RETURNING, not rowcount: psycopg reports -1 for INSERT ... ON CONFLICT.
        inserted = await self.db_session.scalar(
            pg_insert(app_users)
            .values(app_id=app_id, user_id=user_id)
            .on_conflict_do_nothing()
            .returning(app_users.c.user_id)
        )
        await self.db_session.commit()
        return inserted is not None

    async def remove_member(self, app_id: int, user_id: int) -> bool:
        result = await self.db_session.execute(
            delete(app_users).where(
                app_users.c.app_id == app_id, app_users.c.user_id == user_id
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
