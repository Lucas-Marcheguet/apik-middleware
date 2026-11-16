"""Rights of an API key on catalogue models (spec §5.3)."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from domain.catalogue import CatalogueEntry


class Right(StrEnum):
    READ = "read"
    CREATE = "create"
    WRITE = "write"
    UNLINK = "unlink"


# Odoo methods covered by each right. Read-only: the mapping is the spec's.
RIGHT_METHODS: Mapping[Right, frozenset[str]] = MappingProxyType(
    {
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
)

# Stored `method` values are "right:<right>"; the API speaks plain names.
RIGHT_PREFIX = "right:"


def stored_method(right: Right) -> str:
    """The `method` value a right is stored under: "right:<name>"."""
    return RIGHT_PREFIX + right.value


def right_from_stored(method: str) -> Right | None:
    """The right a stored `method` value holds, or None for a row that is not a
    right (no prefix: a per-method row) or names an unknown right."""
    if not method.startswith(RIGHT_PREFIX):
        return None
    try:
        return Right(method.removeprefix(RIGHT_PREFIX))
    except ValueError:
        return None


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


@dataclass
class ReplaceScope:
    """What a rights replace is validated against, read under its locks."""

    revoked: bool  # the key's revocation, as committed when the lock was taken
    entries: list[CatalogueEntry]  # the instance's catalogue entries


class PermissionRepository(Protocol):
    async def list_for_key(self, key_id: int) -> list[KeyPermission]:
        """Models on which the key has at least one right, ordered by model.
        Includes models no longer allowed: their rights are stored but inactive.
        A stored right with an unknown name is skipped (and logged)."""

    async def has_right(self, key_id: int, entry_id: int, right: Right) -> bool:
        """True if the key holds `right` on the catalogue entry."""

    async def lock_for_replace(self, key_id: int, instance_id: int) -> ReplaceScope:
        """Start a replace: lock the key row (FOR UPDATE), then the instance's
        catalogue entries (FOR SHARE), and return them as seen under the locks.
        The locks hold until replace_allowed commits or release rolls back, so
        concurrent replaces of one key run one after the other."""

    async def replace_allowed(
        self, key_id: int, allowed_ids: set[int], grants: dict[int, set[Right]]
    ) -> None:
        """In the transaction lock_for_replace started, replace the key's rights
        on the entries `allowed_ids` by `grants` (entry id -> rights), then
        commit. Rights on other entries, and rows that are not rights, are left
        untouched."""

    async def release(self) -> None:
        """Roll back the transaction lock_for_replace started: nothing written."""
