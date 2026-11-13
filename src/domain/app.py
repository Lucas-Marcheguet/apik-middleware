from dataclasses import asdict, dataclass
from typing import Protocol


@dataclass
class App:
    id: int
    instance_id: int
    name: str
    is_active: bool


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
