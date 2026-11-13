from dataclasses import dataclass
from typing import Protocol


@dataclass
class Instance:
    id: int
    name: str
    odoo_db: str
    url: str


class InstanceRepository(Protocol):
    async def get_by_name(self, name: str) -> Instance | None: ...
