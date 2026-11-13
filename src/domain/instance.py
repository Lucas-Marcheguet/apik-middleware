from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Protocol


class ApiType(StrEnum):
    """Odoo external API used to talk to an instance."""

    XMLRPC = "xmlrpc"
    JSON_2 = "json-2"


@dataclass
class Instance:
    id: int
    name: str
    odoo_db: str
    url: str
    api_type: ApiType
    # Decrypted Odoo API key: kept out of repr() so it never ends up in logs.
    api_key: str = field(repr=False)


@dataclass
class NewInstance:
    name: str
    odoo_db: str
    url: str
    api_type: ApiType
    api_key: str = field(repr=False)


@dataclass
class InstanceChanges:
    """Partial update: a field left to None is not changed."""

    name: str | None = None
    odoo_db: str | None = None
    url: str | None = None
    api_type: ApiType | None = None
    api_key: str | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, object]:
        return {key: value for key, value in asdict(self).items() if value is not None}


class InstanceRepository(Protocol):
    async def get_by_name(self, name: str) -> Instance | None: ...

    async def get_for_user(self, instance_id: int, user_id: int) -> Instance | None:
        """The instance, only if `user_id` is linked to it."""
        ...

    async def list_for_user(self, user_id: int) -> list[Instance]: ...

    async def create(self, data: NewInstance, owner_id: int) -> Instance:
        """Create the instance and link `owner_id` to it (atomic)."""
        ...

    async def update(self, instance_id: int, changes: InstanceChanges) -> Instance | None: ...

    async def delete(self, instance_id: int) -> bool:
        """True if deleted, False if it did not exist. Raises InstanceHasApps."""
        ...
