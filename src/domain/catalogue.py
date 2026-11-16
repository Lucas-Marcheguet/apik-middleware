"""Per-instance catalogue of Odoo models (spec §5.2)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from domain.odoo import OdooModelInfo


class ModelSource(StrEnum):
    SYNC = "sync"
    MANUAL = "manual"


@dataclass
class CatalogueEntry:
    id: int
    instance_id: int
    model: str
    name: str | None
    source: ModelSource
    is_available: bool
    is_allowed: bool


@dataclass
class SyncResult:
    added: int
    updated: int
    unavailable: int
    total: int
    synced_at: datetime


class CatalogueRepository(Protocol):
    async def list_entries(self, instance_id: int) -> list[CatalogueEntry]:
        """The instance's entries, ordered by model."""

    async def get(self, instance_id: int, entry_id: int) -> CatalogueEntry | None: ...

    async def get_by_model(self, instance_id: int, model: str) -> CatalogueEntry | None:
        """The entry of the instance for this Odoo model name."""

    async def set_allowed(
        self, instance_id: int, entry_ids: list[int], allowed: bool
    ) -> int:
        """Set is_allowed on the entries, in one UPDATE. Returns the number of
        rows updated. Raises UnknownModels before writing when an id is not an
        entry of the instance."""

    async def key_counts(self, instance_id: int) -> dict[int, int]:
        """Entry id -> number of distinct API keys with a right on it. Entries
        without rights are absent."""

    async def add_manual(
        self, instance_id: int, model: str, name: str | None
    ) -> CatalogueEntry:
        """Raises CatalogueModelExists when the model is already listed."""

    async def delete_manual(self, instance_id: int, entry_id: int) -> bool:
        """Delete the entry only if it is (still) manual, atomically. False when
        no manual entry has this id: absent, or synced."""

    async def apply_sync(
        self, instance_id: int, models: list[OdooModelInfo], synced_at: datetime
    ) -> SyncResult:
        """Merge Odoo's model list into the catalogue, in one transaction."""

    async def record_sync_error(self, instance_id: int, error: str) -> None:
        """Set models_sync_error only: models_synced_at stays the last success."""

    async def release_connection(self) -> None:
        """Commit, so no connection idles in a transaction during an Odoo call."""
