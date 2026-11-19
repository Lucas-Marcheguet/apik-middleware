from datetime import timedelta
from functools import partial

import httpx
from fastapi import Depends, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from adapters.argon2.security import get_password_hasher
from adapters.odoo import get_odoo_client_factory
from adapters.sqlalchemy.api_key import get_api_key_repository
from adapters.sqlalchemy.call_log import SqlCallLogRepository, get_call_log_repository
from adapters.sqlalchemy.catalogue import get_catalogue_repository
from adapters.sqlalchemy.permission import get_permission_repository
from adapters.sqlalchemy.instance import get_app_repository, get_instance_repository
from adapters.sqlalchemy.sso import (
    get_sso_state_repository,
    get_user_identity_repository,
)
from adapters.sqlalchemy.user import get_user_repository, get_user_session_repository
from config.settings import Settings
from domain.api_key import ApiKeyRepository
from domain.app import App, AppRepository
from domain.call_log import CallLogRepository
from domain.catalogue import CatalogueRepository
from domain.errors import InvalidApiKey, InvalidSession
from domain.instance import InstanceRepository
from domain.network import OutboundPolicy
from domain.odoo import OdooClientFactory
from domain.permission import PermissionRepository
from domain.security import PasswordHasherRepository
from domain.sso import SsoStateRepository, UserIdentityRepository
from domain.user import User, UserRepository, UserSessionRepository

from .access import AccessService
from .api_key import ApiKeyService, AppAuthService
from .auth import AuthService
from .call_logs import CallLogService
from .call_recorder import CallRecorder
from .catalogue import CatalogueService
from .gateway import GatewayService
from .instance import AppService, InstanceService
from .members import MemberService
from .permission import PermissionService
from .sso import SsoService

# auto_error=False: a missing header raises InvalidSession / InvalidApiKey
# (401 via the exception handler in main.py) instead of FastAPI's default 403.
# Users authenticate with `Authorization: Bearer`, apps with `X-API-Key`:
# a credential of one kind is never accepted on the other side.
_bearer = HTTPBearer(auto_error=False)
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_settings(request: Request) -> Settings:
    """Settings loaded once at startup (see lifespan in main.py)."""
    return request.app.state.settings


def get_outbound_policy(request: Request) -> OutboundPolicy:
    """Outbound address policy built once at startup (see lifespan in main.py)."""
    return request.app.state.outbound_policy


def get_call_recorder(request: Request) -> CallRecorder:
    """Call recorder built once at startup (see lifespan in main.py)."""
    return request.app.state.call_recorder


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
        password_login_enabled=settings.password_login_enabled,
    )


def get_sso_transport() -> httpx.AsyncBaseTransport | None:
    """Transport of the SSO HTTP calls: None (the real network) in production,
    overridden by the tests with a mock transport."""
    return None


def get_sso_service(
    settings: Settings = Depends(get_settings),
    auth: AuthService = Depends(get_auth_service),
    users: UserRepository = Depends(get_user_repository),
    identities: UserIdentityRepository = Depends(get_user_identity_repository),
    states: SsoStateRepository = Depends(get_sso_state_repository),
    transport: httpx.AsyncBaseTransport | None = Depends(get_sso_transport),
) -> SsoService:
    return SsoService(settings, auth, users, identities, states, transport)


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


def get_access_service(
    instances: InstanceRepository = Depends(get_instance_repository),
    apps: AppRepository = Depends(get_app_repository),
) -> AccessService:
    return AccessService(instances, apps)


def get_call_log_service(
    request: Request,
    instances: InstanceRepository = Depends(get_instance_repository),
    apps: AppRepository = Depends(get_app_repository),
    logs: CallLogRepository = Depends(get_call_log_repository),
) -> CallLogService:
    timeout_ms = request.app.state.settings.log_query_timeout_ms
    return CallLogService(
        instances,
        apps,
        logs,
        request.app.state.session_factory,
        partial(SqlCallLogRepository, timeout_ms=timeout_ms),
    )


def get_member_service(
    access: AccessService = Depends(get_access_service),
    instances: InstanceRepository = Depends(get_instance_repository),
    apps: AppRepository = Depends(get_app_repository),
    users: UserRepository = Depends(get_user_repository),
) -> MemberService:
    return MemberService(access, instances, apps, users)


def get_catalogue_service(
    access: AccessService = Depends(get_access_service),
    catalogue: CatalogueRepository = Depends(get_catalogue_repository),
    odoo: OdooClientFactory = Depends(get_odoo_client_factory),
) -> CatalogueService:
    return CatalogueService(access, catalogue, odoo)


def get_instance_service(
    access: AccessService = Depends(get_access_service),
    instances: InstanceRepository = Depends(get_instance_repository),
    policy: OutboundPolicy = Depends(get_outbound_policy),
    catalogue: CatalogueService = Depends(get_catalogue_service),
) -> InstanceService:
    return InstanceService(access, instances, policy, catalogue)


def get_app_service(
    access: AccessService = Depends(get_access_service),
    apps: AppRepository = Depends(get_app_repository),
) -> AppService:
    return AppService(access, apps)


def get_api_key_service(
    access: AccessService = Depends(get_access_service),
    api_keys: ApiKeyRepository = Depends(get_api_key_repository),
) -> ApiKeyService:
    return ApiKeyService(access, api_keys)


def get_permission_service(
    access: AccessService = Depends(get_access_service),
    api_keys: ApiKeyRepository = Depends(get_api_key_repository),
    permissions: PermissionRepository = Depends(get_permission_repository),
) -> PermissionService:
    return PermissionService(access, api_keys, permissions)


def get_app_auth_service(
    apps: AppRepository = Depends(get_app_repository),
    api_keys: ApiKeyRepository = Depends(get_api_key_repository),
) -> AppAuthService:
    return AppAuthService(apps, api_keys)


def get_gateway_service(
    instances: InstanceRepository = Depends(get_instance_repository),
    catalogue: CatalogueRepository = Depends(get_catalogue_repository),
    permissions: PermissionRepository = Depends(get_permission_repository),
    odoo: OdooClientFactory = Depends(get_odoo_client_factory),
) -> GatewayService:
    return GatewayService(instances, catalogue, permissions, odoo)


async def get_current_app(
    raw_key: str | None = Depends(_api_key_header),
    service: AppAuthService = Depends(get_app_auth_service),
) -> App:
    """The app calling the route, from the `X-API-Key` header."""
    if not raw_key:
        raise InvalidApiKey("Missing API key")
    return await service.authenticate(raw_key)
