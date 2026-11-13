from datetime import timedelta

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from adapters.argon2.security import get_password_hasher
from adapters.sqlalchemy.user import get_user_repository, get_user_session_repository
from config.settings import Settings
from domain.errors import InvalidSession
from domain.security import PasswordHasherRepository
from domain.user import User, UserRepository, UserSessionRepository

from .auth import AuthService

# auto_error=False: a missing header raises InvalidSession (401 via the
# exception handler in main.py) instead of FastAPI's default 403.
_bearer = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    """Settings loaded once at startup (see lifespan in main.py)."""
    return request.app.state.settings


def get_auth_service(
    settings: Settings = Depends(get_settings),
    users: UserRepository = Depends(get_user_repository),
    sessions: UserSessionRepository = Depends(get_user_session_repository),
    hasher: PasswordHasherRepository = Depends(get_password_hasher),
) -> AuthService:
    return AuthService(
        users,
        sessions,
        hasher=hasher,
        session_ttl=timedelta(minutes=settings.session_ttl_minutes),
        login_response_time=timedelta(milliseconds=settings.login_response_time_ms),
    )


def get_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """Raw token from the `Authorization: Bearer <token>` header."""
    if credentials is None:
        raise InvalidSession("Missing bearer token")
    return credentials.credentials


async def get_current_user(
    token: str = Depends(get_bearer_token),
    service: AuthService = Depends(get_auth_service),
) -> User:
    return await service.authenticate(token)
