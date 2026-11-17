from domain.access import Role
from datetime import datetime, timezone

from domain.app import DEBUG_WINDOW, App, AppChanges, AppRepository, NewApp
from domain.errors import AppNotFound, InstanceNotFound, OdooError
from domain.instance import Instance, InstanceChanges, InstanceRepository, NewInstance
from domain.network import OutboundPolicy
from domain.user import User

from .access import AccessService
from .catalogue import CatalogueService

# Changing one of these changes what Odoo sees: the catalogue is re-synced.
CONNECTION_FIELDS = {"url", "odoo_db", "api_type", "odoo_login", "api_key"}


class InstanceService:
    """Instances are visible to their admins (instance_users) and to the members
    of their apps (app_users); only admins change them. Visibility rules live
    in AccessService: any other instance is reported as not found."""

    def __init__(
        self,
        access: AccessService,
        instances: InstanceRepository,
        policy: OutboundPolicy,
        catalogue: CatalogueService,
    ):
        self.access = access
        self.instances = instances
        self.policy = policy
        self.catalogue = catalogue

    async def list_instances(self, user: User) -> list[tuple[Instance, Role]]:
        return await self.instances.list_visible(user.id)

    async def get_instance(self, user: User, instance_id: int) -> tuple[Instance, Role]:
        return await self.access.instance(user, instance_id)

    async def create_instance(self, user: User, data: NewInstance) -> Instance:
        self.policy.check_url(data.url)
        # The creator becomes the first admin of the new instance.
        instance = await self.instances.create(data, owner_id=user.id)
        return await self._sync_after_save(user, instance)

    async def _sync_after_save(self, user: User, instance: Instance) -> Instance:
        """Sync the catalogue; a failure never blocks the save (spec §5.2) and is
        reported in the returned instance (models_sync_error)."""
        try:
            await self.catalogue.run_sync(instance)
        except OdooError:
            pass  # already recorded on the instance by run_sync
        return (await self.access.instance(user, instance.id))[0]

    async def update_instance(
        self, user: User, instance_id: int, changes: InstanceChanges
    ) -> Instance:
        await self.access.admin_instance(user, instance_id)
        if changes.url is not None:
            self.policy.check_url(changes.url)
        updated = await self.instances.update(instance_id, changes)
        if updated is None:  # deleted in the meantime
            raise InstanceNotFound()
        if CONNECTION_FIELDS & changes.as_dict().keys():
            return await self._sync_after_save(user, updated)
        return updated

    async def delete_instance(self, user: User, instance_id: int) -> None:
        await self.access.admin_instance(user, instance_id)
        # Raises InstanceHasApps while apps remain (ON DELETE RESTRICT).
        if not await self.instances.delete(instance_id):
            raise InstanceNotFound()


class AppService:
    """Apps are always reached through their instance. Admins see and manage
    every app of their instances; members only see their own apps."""

    def __init__(self, access: AccessService, apps: AppRepository):
        self.access = access
        self.apps = apps

    async def list_visible_apps(self, user: User) -> list[App]:
        """Every app the user can see, across all instances."""
        return await self.apps.list_visible(user.id)

    async def list_apps(self, user: User, instance_id: int) -> list[App]:
        _, role = await self.access.instance(user, instance_id)
        if role == Role.ADMIN:
            return await self.apps.list_for_instance(instance_id)
        return await self.apps.list_for_member(instance_id, user.id)

    async def get_app(self, user: User, instance_id: int, app_id: int) -> App:
        app, _ = await self.access.app(user, instance_id, app_id)
        return app

    async def create_app(self, user: User, instance_id: int, data: NewApp) -> App:
        await self.access.admin_instance(user, instance_id)
        return await self.apps.create(instance_id, data)

    async def update_app(
        self, user: User, instance_id: int, app_id: int, changes: AppChanges
    ) -> App:
        await self.access.admin_instance(user, instance_id)
        app = await self.apps.update(instance_id, app_id, changes)
        if app is None:
            raise AppNotFound()
        return app

    async def set_debug(
        self, user: User, instance_id: int, app_id: int, enabled: bool
    ) -> App:
        """Open a 24 h debug window (restarted if already open), or close it."""
        await self.access.admin_instance(user, instance_id)
        until = datetime.now(timezone.utc) + DEBUG_WINDOW if enabled else None
        app = await self.apps.set_debug_until(instance_id, app_id, until)
        if app is None:
            raise AppNotFound()
        return app

    async def delete_app(self, user: User, instance_id: int, app_id: int) -> None:
        await self.access.admin_instance(user, instance_id)
        if not await self.apps.delete(instance_id, app_id):
            raise AppNotFound()
