"""Rights of an API key on catalogue models (spec §5.3)."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class Right(StrEnum):
    READ = "read"
    CREATE = "create"
    WRITE = "write"
    UNLINK = "unlink"


# Odoo methods covered by each right.
RIGHT_METHODS: dict[Right, frozenset[str]] = {
    Right.READ: frozenset(
        {
            "read",
            "search",
            "search_read",
            "search_count",
            "fields_get",
            "name_search",
            "read_group",
        }
    ),
    Right.CREATE: frozenset({"create"}),
    Right.WRITE: frozenset({"write"}),
    Right.UNLINK: frozenset({"unlink"}),
}

# Stored `method` values are "right:<right>"; the API speaks plain names.
RIGHT_PREFIX = "right:"


def right_for_method(method: str) -> Right | None:
    """The right a method needs, or None when no right covers it."""
    for right, methods in RIGHT_METHODS.items():
        if method in methods:
            return right
    return None


@dataclass
class KeyPermission:
    model_id: int
    model: str
    is_available: bool
    is_allowed: bool
    rights: list[Right]  # in enum order


class PermissionRepository(Protocol):
    async def list_for_key(self, key_id: int) -> list[KeyPermission]:
        """Models on which the key has at least one right, ordered by model.
        Includes models no longer allowed: their rights are stored but inactive."""

    async def replace_allowed(
        self, key_id: int, instance_id: int, grants: dict[int, set[Right]]
    ) -> None:
        """In one transaction, replace the key's rights on the instance's allowed
        entries by `grants` (entry id -> rights). Rights on entries that are not
        allowed are left untouched."""
