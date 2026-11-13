from domain.access import Role
from domain.app import App, AppRepository
from domain.errors import AppNotFound, InstanceNotFound, NotInstanceAdmin
from domain.instance import Instance, InstanceRepository
from domain.user import User


class AccessService:
    """What a user may reach. The one place the visibility rules live.

    - Unrelated user: InstanceNotFound / AppNotFound (existence never leaks).
    - Related but insufficient role: NotInstanceAdmin (403).
    """

    def __init__(self, instances: InstanceRepository, apps: AppRepository):
        self.instances = instances
        self.apps = apps

    async def instance(self, user: User, instance_id: int) -> tuple[Instance, Role]:
        visible = await self.instances.get_visible(instance_id, user.id)
        if visible is None:
            raise InstanceNotFound()
        return visible

    async def admin_instance(self, user: User, instance_id: int) -> Instance:
        instance, role = await self.instance(user, instance_id)
        if role != Role.ADMIN:
            raise NotInstanceAdmin()
        return instance

    async def app(self, user: User, instance_id: int, app_id: int) -> tuple[App, Role]:
        """The app, if the user is an admin of its instance or a member of it."""
        _, role = await self.instance(user, instance_id)
        app = await self.apps.get(instance_id, app_id)
        if app is None:
            raise AppNotFound()
        if role != Role.ADMIN and not await self.apps.is_member(app.id, user.id):
            raise AppNotFound()
        return app, role
