from domain.app import App, AppRepository
from domain.errors import (
    AlreadyAppMember,
    AlreadyInstanceAdmin,
    AppNotFound,
    UserNotFound,
)
from domain.instance import InstanceRepository
from domain.user import User, UserRepository

from .access import AccessService


class MemberService:
    """Instance admins and app members. Every operation is admin-only."""

    def __init__(
        self,
        access: AccessService,
        instances: InstanceRepository,
        apps: AppRepository,
        users: UserRepository,
    ):
        self.access = access
        self.instances = instances
        self.apps = apps
        self.users = users

    async def _find_user(self, identifier: str) -> User:
        """By username first, then by email: an exact username always wins."""
        user = await self.users.get_by_username(identifier)
        if user is None:
            user = await self.users.get_by_email(identifier)
        if user is None:
            raise UserNotFound()
        return user

    async def _admin_app(self, user: User, instance_id: int, app_id: int) -> App:
        await self.access.admin_instance(user, instance_id)
        app = await self.apps.get(instance_id, app_id)
        if app is None:
            raise AppNotFound()
        return app

    # ---------------------------------------------------------------- admins

    async def list_admins(self, user: User, instance_id: int) -> list[User]:
        await self.access.admin_instance(user, instance_id)
        return await self.instances.list_admins(instance_id)

    async def add_admin(self, user: User, instance_id: int, identifier: str) -> User:
        await self.access.admin_instance(user, instance_id)
        target = await self._find_user(identifier)
        if not await self.instances.add_admin(instance_id, target.id):
            raise AlreadyInstanceAdmin()
        return target

    async def remove_admin(self, user: User, instance_id: int, target_id: int) -> None:
        await self.access.admin_instance(user, instance_id)
        # Raises LastInstanceAdmin when target is the only admin.
        if not await self.instances.remove_admin(instance_id, target_id):
            raise UserNotFound()

    # --------------------------------------------------------------- members

    async def list_app_members(
        self, user: User, instance_id: int, app_id: int
    ) -> list[User]:
        app = await self._admin_app(user, instance_id, app_id)
        return await self.apps.list_members(app.id)

    async def add_app_member(
        self, user: User, instance_id: int, app_id: int, identifier: str
    ) -> User:
        app = await self._admin_app(user, instance_id, app_id)
        target = await self._find_user(identifier)
        if not await self.apps.add_member(app.id, target.id):
            raise AlreadyAppMember()
        return target

    async def remove_app_member(
        self, user: User, instance_id: int, app_id: int, target_id: int
    ) -> None:
        app = await self._admin_app(user, instance_id, app_id)
        if not await self.apps.remove_member(app.id, target_id):
            raise UserNotFound()
