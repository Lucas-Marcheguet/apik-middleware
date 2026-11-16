import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from domain.api_key import ApiKey, ApiKeyRepository
from domain.app import App, AppRepository
from domain.errors import ApiKeyNotFound, AppDisabled, InvalidApiKey, InvalidCopySource
from domain.user import User

from .access import AccessService
from .auth import hash_token

# Raw key format: "apk_" + 43 url-safe chars (256 random bits). The fixed
# prefix makes leaked keys easy to recognise (logs, secret scanners).
API_KEY_PREFIX = "apk_"
DISPLAY_PREFIX_LENGTH = len(API_KEY_PREFIX) + 8


class ApiKeyService:
    """User side: manage the keys of an app, through its instance. Allowed to
    the instance's admins and to the app's members (see AccessService.app)."""

    def __init__(self, access: AccessService, api_keys: ApiKeyRepository):
        self.access = access
        self.api_keys = api_keys

    async def _get_app(self, user: User, instance_id: int, app_id: int) -> App:
        app, _ = await self.access.app(user, instance_id, app_id)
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
        copy_permissions_from: int | None = None,
    ) -> tuple[str, ApiKey]:
        """Returns the raw key (the only time it exists in clear) and its record."""
        app = await self._get_app(user, instance_id, app_id)
        if (
            copy_permissions_from is not None
            and await self.api_keys.get(app.id, copy_permissions_from) is None
        ):
            raise InvalidCopySource()
        raw_key = API_KEY_PREFIX + secrets.token_urlsafe(32)
        key = await self.api_keys.create(
            app_id=app.id,
            key_hash=hash_token(raw_key),
            prefix=raw_key[:DISPLAY_PREFIX_LENGTH],
            created_at=datetime.now(timezone.utc),
            expires_at=expires_at,
            copy_permissions_from=copy_permissions_from,
        )
        return raw_key, key

    async def revoke_key(
        self, user: User, instance_id: int, app_id: int, key_id: int
    ) -> None:
        app = await self._get_app(user, instance_id, app_id)
        revoked = await self.api_keys.revoke(app.id, key_id, at=datetime.now(timezone.utc))
        if revoked is None:
            raise ApiKeyNotFound()


@dataclass(frozen=True)
class AppCaller:
    """The app and the key of a call."""

    app: App
    key: ApiKey


class AppAuthService:
    """App side: resolve a raw `X-API-Key` to its app."""

    def __init__(self, apps: AppRepository, api_keys: ApiKeyRepository):
        self.apps = apps
        self.api_keys = api_keys

    async def resolve(self, raw_key: str) -> AppCaller:
        """The app and key behind a raw key. Does not check `is_active`: a call
        of a disabled app can still be attributed to it (call log)."""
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
        return AppCaller(app=app, key=key)

    async def authenticate(self, raw_key: str) -> App:
        caller = await self.resolve(raw_key)
        if not caller.app.is_active:
            raise AppDisabled()
        return caller.app
