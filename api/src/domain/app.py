from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from domain.user import User


DEBUG_WINDOW = timedelta(hours=24)


@dataclass
class App:
    id: int
    instance_id: int
    name: str
    is_active: bool
    uuid: UUID
    debug_until: datetime | None = None


@dataclass
class NewApp:
    name: str
    is_active: bool = True


@dataclass
class AppChanges:
    """Partial update: a field left to None is not changed."""

    name: str | None = None
    is_active: bool | None = None

    def as_dict(self) -> dict[str, object]:
        return {key: value for key, value in asdict(self).items() if value is not None}


class AppRepository(Protocol):
    """Every method is scoped to one instance: an app id from another instance
    is treated as not found."""

    async def get(self, instance_id: int, app_id: int) -> App | None: ...

    async def get_by_id(self, app_id: int) -> App | None:
        """Unscoped lookup, for app authentication (the key gives the app id)."""
        ...

    async def list_for_instance(self, instance_id: int) -> list[App]: ...

    async def create(self, instance_id: int, data: NewApp) -> App: ...

    async def update(self, instance_id: int, app_id: int, changes: AppChanges) -> App | None: ...

    async def delete(self, instance_id: int, app_id: int) -> bool: ...

    async def set_debug_until(
        self, instance_id: int, app_id: int, until: datetime | None
    ) -> App | None:
        """Open (or close, with None) the debug window. None if the app is not found."""
        ...

    async def list_visible(self, user_id: int) -> list[App]:
        """Every app the user sees, across instances: all apps of the instances
        they are admin of, plus the apps they are a member of. Each app once,
        ordered by instance id, then name."""
        ...

    async def list_for_member(self, instance_id: int, user_id: int) -> list[App]:
        """The instance's apps the user is a member of, by id."""
        ...

    async def is_member(self, app_id: int, user_id: int) -> bool: ...

    async def list_members(self, app_id: int) -> list[User]: ...

    async def add_member(self, app_id: int, user_id: int) -> bool:
        """False if the user is already a member."""
        ...

    async def remove_member(self, app_id: int, user_id: int) -> bool:
        """False if the user was not a member."""
        ...
