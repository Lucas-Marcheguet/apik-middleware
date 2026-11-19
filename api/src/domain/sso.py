from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class SsoState:
    provider_id: str
    nonce: str
    code_verifier: str
    binding_hash: str


class SsoStateRepository(Protocol):
    async def create(
        self,
        state_hash: str,
        provider_id: str,
        nonce: str,
        code_verifier: str,
        binding_hash: str,
        expires_at: datetime,
    ) -> None: ...

    async def consume(self, state_hash: str, provider_id: str) -> SsoState | None:
        """Atomically delete and return a live (unexpired) state: single use."""
        ...

    async def purge_expired(self) -> None: ...

    async def count_live(self) -> int: ...


class UserIdentityRepository(Protocol):
    async def get_user_id(self, provider_id: str, subject: str) -> int | None: ...

    async def create(self, user_id: int, provider_id: str, subject: str) -> None: ...
