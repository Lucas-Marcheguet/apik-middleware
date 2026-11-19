from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class User:
    id: int
    username: str
    email: str


class UserRepository(Protocol):
    async def get_by_username(self, username: str) -> User | None: ...

    async def get_by_email(self, email: str) -> User | None: ...

    async def get_by_id(self, id: int) -> User | None: ...

    async def find_by_email_insensitive(self, email: str) -> User | None: ...

    async def create(
        self, username: str, email: str, password_hash: str | None
    ) -> User: ...

    async def get_password_hash(self, username: str) -> str | None: ...


@dataclass
class UserSession:
    user_id: int
    token_hash: str
    created_at: datetime
    expires_at: datetime


class UserSessionRepository(Protocol):
    async def get_by_token_hash(self, token_hash: str) -> UserSession | None: ...

    async def get_by_user_id(self, user_id: int) -> UserSession | None: ...

    async def create(
        self, user_id: int, token_hash: str, created_at: datetime, expires_at: datetime
    ) -> UserSession: ...

    async def delete(self, token_hash: str) -> None: ...

    async def delete_expired(self) -> None: ...

    async def clear_user_sessions(self, user_id: int) -> None: ...
