import secrets
from datetime import datetime, timezone

from domain.api_key import ApiKey, ApiKeyRepository
from domain.app import App, AppRepository
from domain.errors import (
    ApiKeyNotFound,
    AppDisabled,
    AppNotFound,
    InstanceNotFound,
    InvalidApiKey,
)
from domain.instance import InstanceRepository
from domain.user import User

from .auth import hash_token

# Raw key format: "apk_" + 43 url-safe chars (256 random bits). The fixed
# prefix makes leaked keys easy to recognise (logs, secret scanners).
API_KEY_PREFIX = "apk_"
DISPLAY_PREFIX_LENGTH = len(API_KEY_PREFIX) + 8


class ApiKeyService:
    """User side: manage the keys of an app, through its instance (the user must
    have access to the instance, and the app must belong to it)."""

    def __init__(
        self,
        instances: InstanceRepository,
        apps: AppRepository,
        api_keys: ApiKeyRepository,
    ):
        self.instances = instances
        self.apps = apps
        self.api_keys = api_keys

    async def _get_app(self, user: User, instance_id: int, app_id: int) -> App:
        if await self.instances.get_for_user(instance_id, user.id) is None:
            raise InstanceNotFound()
        app = await self.apps.get(instance_id, app_id)
        if app is None:
            raise AppNotFound()
        return app

    async def list_keys(self, user: User, instance_id: int, app_id: int) -> list[ApiKey]:
        app = await self._get_app(user, instance_id, app_id)
        return await self.api_keys.list_for_app(app.id)

    async def create_key(
        self,
        user: User,
        instance_id: int,
        app_id: int,
        expires_at: datetime | None = None,
    ) -> tuple[str, ApiKey]:
        """Returns the raw key (the only time it exists in clear) and its record."""
        app = await self._get_app(user, instance_id, app_id)
        raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
        key = await self.api_keys.create(
            app_id=app.id,
            key_hash=hash_token(raw_key),
            prefix=raw_key[:DISPLAY_PREFIX_LENGTH],
            created_at=datetime.now(timezone.utc),
            expires_at=expires_at,
        )
        return raw_key, key

    async def revoke_key(
        self, user: User, instance_id: int, app_id: int, key_id: int
    ) -> None:
        app = await self._get_app(user, instance_id, app_id)
        revoked = await self.api_keys.revoke(app.id, key_id, at=datetime.now(timezone.utc))
        if revoked is None:
            raise ApiKeyNotFound()


class AppAuthService:
    """App side: resolve a raw `X-API-Key` to its app."""

    def __init__(self, apps: AppRepository, api_keys: ApiKeyRepository):
        self.apps = apps
        self.api_keys = api_keys

    async def authenticate(self, raw_key: str) -> App:
        key = await self.api_keys.get_by_hash(hash_token(raw_key))
        if key is None:
            raise InvalidApiKey()
        # Detailed reasons below are only visible to someone holding a real key.
        if key.revoked_at is not None:
            raise InvalidApiKey("API key revoked")
        if key.expires_at is not None and key.expires_at <= datetime.now(timezone.utc):
            raise InvalidApiKey("API key expired")
        app = await self.apps.get_by_id(key.app_id)
        if app is None:
            raise InvalidApiKey()
        if not app.is_active:
            raise AppDisabled()
        return app
