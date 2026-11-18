import asyncio
import hashlib
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone

from domain.errors import InvalidCredentials, InvalidSession, PasswordLoginDisabled
from domain.security import PasswordHasherRepository
from domain.user import User, UserRepository, UserSession, UserSessionRepository

_logger = logging.getLogger(__name__)


def hash_token(token: str) -> str:
    """Session tokens are high-entropy random values: a plain SHA-256 is enough
    (and deterministic, which the lookup by hash requires). Never use argon2 here."""
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        sessions: UserSessionRepository,
        hasher: PasswordHasherRepository,
        session_ttl: timedelta,
        login_response_time: timedelta,
        password_login_enabled: bool = True,
    ):
        self.users = users
        self.sessions = sessions
        self.hasher = hasher
        self.session_ttl = session_ttl
        self.login_response_time = login_response_time
        self.password_login_enabled = password_login_enabled

    async def authenticate(self, token: str) -> User:
        """Resolve a raw bearer token to its user, or raise InvalidSession."""
        token_hash = hash_token(token)
        session = await self.sessions.get_by_token_hash(token_hash)
        if not session:
            raise InvalidSession()
        if session.expires_at <= datetime.now(timezone.utc):
            await self.sessions.delete(token_hash)
            raise InvalidSession("Session expired")
        user = await self.users.get_by_id(session.user_id)
        if not user:
            raise InvalidSession()
        return user

    async def login(self, username: str, password: str) -> tuple[str, UserSession]:
        """Check credentials and open a session, in a fixed response time.

        Returns the raw token (only time it exists in clear) and the stored session.
        Success and every failure (unknown user, wrong password) are padded to
        `login_response_time`, so timing does not leak which usernames exist.
        Refused up front (403) when password login is disabled (SSO configured).
        """
        if not self.password_login_enabled:
            raise PasswordLoginDisabled()
        target = self.login_response_time.total_seconds()
        start = time.monotonic()
        try:
            return await self._check_credentials_and_open_session(username, password)
        finally:
            elapsed = time.monotonic() - start
            if elapsed < target:
                # Non-blocking: other requests keep being served meanwhile.
                await asyncio.sleep(target - elapsed)
            else:
                _logger.warning(
                    "Login took %.3fs, above login_response_time (%.3fs): "
                    "timing is no longer constant, raise the setting.",
                    elapsed,
                    target,
                )

    async def _check_credentials_and_open_session(
        self, username: str, password: str
    ) -> tuple[str, UserSession]:
        user = await self.users.get_by_username(username)
        if not user:
            raise InvalidCredentials()
        password_hash = await self.users.get_password_hash(username)
        if not password_hash:
            # SSO-only user: same answer and same path as an unknown user.
            raise InvalidCredentials()
        # argon2 is CPU-bound (~tens of ms): keep it off the event loop.
        valid = await asyncio.to_thread(self.hasher.verify, password, password_hash)
        if not valid:
            raise InvalidCredentials()
        return await self.create_session(user.id)

    async def create_session(self, user_id: int) -> tuple[str, UserSession]:
        # One active session per user: a new login revokes the previous one.
        await self.sessions.clear_user_sessions(user_id)
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        session = await self.sessions.create(
            user_id=user_id,
            token_hash=hash_token(token),
            created_at=now,
            expires_at=now + self.session_ttl,
        )
        return token, session

    async def logout(self, token: str) -> None:
        token_hash = hash_token(token)
        session = await self.sessions.get_by_token_hash(token_hash)
        if not session:
            raise InvalidSession()
        await self.sessions.delete(token_hash)

    async def register(self, username: str, password: str, email: str) -> User:
        if not self.password_login_enabled:
            raise PasswordLoginDisabled()
        hashed_password = await asyncio.to_thread(self.hasher.hash, password)
        return await self.users.create(
            username=username, email=email, password_hash=hashed_password
        )
