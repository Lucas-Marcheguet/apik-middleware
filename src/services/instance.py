from domain.app import App, AppChanges, AppRepository, NewApp
from domain.errors import AppNotFound, InstanceNotFound
from domain.instance import Instance, InstanceChanges, InstanceRepository, NewInstance
from domain.user import User


class InstanceService:
    """Instances are only visible to the users linked to them (instance_users).

    Any other instance is reported as not found, so its existence never leaks.
    """

    def __init__(self, instances: InstanceRepository):
        self.instances = instances

    async def list_instances(self, user: User) -> list[Instance]:
        return await self.instances.list_for_user(user.id)

    async def get_instance(self, user: User, instance_id: int) -> Instance:
        instance = await self.instances.get_for_user(instance_id, user.id)
        if instance is None:
            raise InstanceNotFound()
        return instance

    async def create_instance(self, user: User, data: NewInstance) -> Instance:
        # The creator is linked to the new instance, so it can manage it.
        return await self.instances.create(data, owner_id=user.id)

    async def update_instance(
        self, user: User, instance_id: int, changes: InstanceChanges
    ) -> Instance:
        await self.get_instance(user, instance_id)
        updated = await self.instances.update(instance_id, changes)
        if updated is None:  # deleted in the meantime
            raise InstanceNotFound()
        return updated

    async def delete_instance(self, user: User, instance_id: int) -> None:
        await self.get_instance(user, instance_id)
        # Raises InstanceHasApps while apps remain (ON DELETE RESTRICT).
        if not await self.instances.delete(instance_id):
            raise InstanceNotFound()


class AppService:
    """Apps are always reached through their instance: the caller must have
    access to the instance, and the app must belong to it."""

    def __init__(self, instances: InstanceRepository, apps: AppRepository):
        self.instances = instances
        self.apps = apps

    async def _check_instance_access(self, user: User, instance_id: int) -> None:
        if await self.instances.get_for_user(instance_id, user.id) is None:
            raise InstanceNotFound()

    async def list_apps(self, user: User, instance_id: int) -> list[App]:
        await self._check_instance_access(user, instance_id)
        return await self.apps.list_for_instance(instance_id)

    async def get_app(self, user: User, instance_id: int, app_id: int) -> App:
        await self._check_instance_access(user, instance_id)
        app = await self.apps.get(instance_id, app_id)
        if app is None:
            raise AppNotFound()
        return app

    async def create_app(self, user: User, instance_id: int, data: NewApp) -> App:
        await self._check_instance_access(user, instance_id)
        return await self.apps.create(instance_id, data)

    async def update_app(
        self, user: User, instance_id: int, app_id: int, changes: AppChanges
    ) -> App:
        await self._check_instance_access(user, instance_id)
        app = await self.apps.update(instance_id, app_id, changes)
        if app is None:
            raise AppNotFound()
        return app

    async def delete_app(self, user: User, instance_id: int, app_id: int) -> None:
        await self._check_instance_access(user, instance_id)
        if not await self.apps.delete(instance_id, app_id):
            raise AppNotFound()
