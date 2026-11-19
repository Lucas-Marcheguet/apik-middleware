"""Ports of the Odoo adapters (spec §5.2)."""

from dataclasses import dataclass
from typing import Any, Protocol

from domain.instance import Instance


@dataclass(frozen=True)
class OdooModelInfo:
    model: str
    name: str


class OdooClient(Protocol):
    async def list_models(self) -> list[OdooModelInfo]: ...

    async def call(
        self,
        model: str,
        method: str,
        ids: list[int] | None,
        params: dict[str, Any],
        context: dict[str, Any] | None,
    ) -> Any: ...


class OdooClientFactory(Protocol):
    def for_instance(self, instance: Instance) -> OdooClient: ...
