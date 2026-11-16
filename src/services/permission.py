from domain.api_key import ApiKeyRepository
from domain.errors import (
    ApiKeyNotFound,
    ApiKeyRevoked,
    DuplicateModel,
    ModelNotAllowed,
    UnknownModels,
)
from domain.permission import KeyPermission, PermissionRepository, Right
from domain.user import User

from .access import AccessService


class PermissionService:
    """Rights of an API key on the models its instance allows for apps. Open to
    the instance's admins and to the app's members (see AccessService.app)."""

    def __init__(
        self,
        access: AccessService,
        api_keys: ApiKeyRepository,
        permissions: PermissionRepository,
    ):
        self.access = access
        self.api_keys = api_keys
        self.permissions = permissions

    async def _get_key(self, user: User, instance_id: int, app_id: int, key_id: int):
        app, _ = await self.access.app(user, instance_id, app_id)
        key = await self.api_keys.get(app.id, key_id)
        if key is None:
            raise ApiKeyNotFound()
        return key

    async def get(
        self, user: User, instance_id: int, app_id: int, key_id: int
    ) -> list[KeyPermission]:
        key = await self._get_key(user, instance_id, app_id, key_id)
        return await self.permissions.list_for_key(key.id)

    async def replace(
        self,
        user: User,
        instance_id: int,
        app_id: int,
        key_id: int,
        grants: list[tuple[int, list[Right]]],
    ) -> list[KeyPermission]:
        """Replace the key's rights on the allowed models. Everything is
        validated before anything is written, against the key and the catalogue
        as locked for the write: concurrent replaces of one key are serialised,
        and the last one wins whole."""
        key = await self._get_key(user, instance_id, app_id, key_id)
        scope = await self.permissions.lock_for_replace(key.id, instance_id)
        try:
            if scope.revoked:
                raise ApiKeyRevoked()
            ids = [model_id for model_id, _ in grants]
            if len(set(ids)) != len(ids):
                raise DuplicateModel()
            entries = {e.id: e for e in scope.entries}
            if unknown := [i for i in ids if i not in entries]:
                raise UnknownModels("model_id", unknown)
            for model_id in ids:
                if not entries[model_id].is_allowed:
                    raise ModelNotAllowed(entries[model_id].model)
            await self.permissions.replace_allowed(
                key.id,
                {e.id for e in scope.entries if e.is_allowed},
                {model_id: set(rights) for model_id, rights in grants},
            )
        except BaseException:
            await self.permissions.release()
            raise
        return await self.permissions.list_for_key(key.id)
