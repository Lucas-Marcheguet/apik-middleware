from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class ApiKey:
    """An app's API key, without its secret (only the hash is stored)."""

    id: int
    app_id: int
    prefix: str  # first characters of the raw key, for display
    created_at: datetime
    expires_at: datetime | None  # None = never expires
    revoked_at: datetime | None  # None = not revoked


class ApiKeyRepository(Protocol):
    async def get_by_hash(self, key_hash: str) -> ApiKey | None: ...

    async def get(self, app_id: int, key_id: int) -> ApiKey | None:
        """None if the key does not belong to the app."""
        ...

    async def list_for_app(self, app_id: int) -> list[ApiKey]: ...

    async def create(
        self,
        app_id: int,
        key_hash: str,
        prefix: str,
        created_at: datetime,
        expires_at: datetime | None,
        copy_permissions_from: int | None = None,
    ) -> ApiKey:
        """`copy_permissions_from`: id of a key whose rights are copied as is."""
        ...

    async def revoke(self, app_id: int, key_id: int, at: datetime) -> ApiKey | None:
        """Mark the key revoked (idempotent). None if it does not belong to the app."""
        ...
