"""Instance and app management, for authenticated users (bearer session)."""

from dataclasses import asdict
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response, status

from config.settings import Settings
from domain.api_key import ApiKey
from domain.app import App, AppChanges, NewApp
from domain.access import Role
from domain.instance import Instance, InstanceChanges, NewInstance
from domain.user import User
from schemas.common import DbId
from schemas.instances.api_key import (
    ApiKeyCreate,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
)
from schemas.instances.permission import PermissionResponse, PermissionRow
from schemas.instances.app import AppCreate, AppDebugUpdate, AppResponse, AppUpdate
from schemas.instances.instance import InstanceCreate, InstanceResponse, InstanceUpdate
from services import (
    get_api_key_service,
    get_app_service,
    get_current_user,
    get_instance_service,
    get_permission_service,
    get_settings,
)
from services.api_key import ApiKeyService
from services.instance import AppService, InstanceService
from services.permission import PermissionService

router = APIRouter(prefix="/instances", tags=["instances"])

CurrentUser = Annotated[User, Depends(get_current_user)]
Instances = Annotated[InstanceService, Depends(get_instance_service)]
Apps = Annotated[AppService, Depends(get_app_service)]
ApiKeys = Annotated[ApiKeyService, Depends(get_api_key_service)]
Permissions = Annotated[PermissionService, Depends(get_permission_service)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def _instance_out(instance: Instance, role: Role, tz: ZoneInfo) -> dict:
    """Dates rendered in the configured timezone (APP_TIMEZONE).

    InstanceResponse leaves api_key out (write-only) and odoo_login out for
    members.
    """
    data = {**asdict(instance), "role": role}
    if data["models_synced_at"] is not None:
        data["models_synced_at"] = data["models_synced_at"].astimezone(tz)
    return data


def _api_key_out(key: ApiKey, tz: ZoneInfo) -> dict:
    """Dates rendered in the configured timezone (APP_TIMEZONE)."""
    data = asdict(key)
    for name in ("created_at", "expires_at", "revoked_at"):
        if data[name] is not None:
            data[name] = data[name].astimezone(tz)
    return data


def _app_out(app: App, tz: ZoneInfo) -> dict:
    """Dates rendered in the configured timezone (APP_TIMEZONE)."""
    data = asdict(app)
    if data["debug_until"] is not None:
        data["debug_until"] = data["debug_until"].astimezone(tz)
    return data


# ---------------------------------------------------------------- instances


@router.get("", response_model=list[InstanceResponse])
async def list_instances(user: CurrentUser, service: Instances, settings: AppSettings):
    return [
        _instance_out(instance, role, settings.tzinfo)
        for instance, role in await service.list_instances(user)
    ]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=InstanceResponse)
async def create_instance(
    body: InstanceCreate, user: CurrentUser, service: Instances, settings: AppSettings
):
    instance = await service.create_instance(user, NewInstance(**body.model_dump()))
    return _instance_out(instance, Role.ADMIN, settings.tzinfo)  # the creator is its first admin


@router.get("/{instance_id}", response_model=InstanceResponse)
async def get_instance(
    instance_id: DbId, user: CurrentUser, service: Instances, settings: AppSettings
):
    return _instance_out(*await service.get_instance(user, instance_id), settings.tzinfo)


@router.patch("/{instance_id}", response_model=InstanceResponse)
async def update_instance(
    instance_id: DbId,
    body: InstanceUpdate,
    user: CurrentUser,
    service: Instances,
    settings: AppSettings,
):
    changes = InstanceChanges(**body.model_dump(exclude_unset=True))
    instance = await service.update_instance(user, instance_id, changes)
    return _instance_out(instance, Role.ADMIN, settings.tzinfo)  # only admins may update


@router.delete("/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_instance(instance_id: DbId, user: CurrentUser, service: Instances):
    await service.delete_instance(user, instance_id)


# --------------------------------------------------------------------- apps


@router.get("/{instance_id}/apps", response_model=list[AppResponse])
async def list_apps(
    instance_id: DbId, user: CurrentUser, service: Apps, settings: AppSettings
):
    apps = await service.list_apps(user, instance_id)
    return [_app_out(app, settings.tzinfo) for app in apps]


@router.post(
    "/{instance_id}/apps",
    status_code=status.HTTP_201_CREATED,
    response_model=AppResponse,
)
async def create_app(
    instance_id: DbId,
    body: AppCreate,
    user: CurrentUser,
    service: Apps,
    settings: AppSettings,
):
    app = await service.create_app(user, instance_id, NewApp(**body.model_dump()))
    return _app_out(app, settings.tzinfo)


@router.get("/{instance_id}/apps/{app_id}", response_model=AppResponse)
async def get_app(
    instance_id: DbId,
    app_id: DbId,
    user: CurrentUser,
    service: Apps,
    settings: AppSettings,
):
    return _app_out(await service.get_app(user, instance_id, app_id), settings.tzinfo)


@router.patch("/{instance_id}/apps/{app_id}", response_model=AppResponse)
async def update_app(
    instance_id: DbId,
    app_id: DbId,
    body: AppUpdate,
    user: CurrentUser,
    service: Apps,
    settings: AppSettings,
):
    changes = AppChanges(**body.model_dump(exclude_unset=True))
    app = await service.update_app(user, instance_id, app_id, changes)
    return _app_out(app, settings.tzinfo)


@router.put("/{instance_id}/apps/{app_id}/debug", response_model=AppResponse)
async def set_app_debug(
    instance_id: DbId,
    app_id: DbId,
    body: AppDebugUpdate,
    user: CurrentUser,
    service: Apps,
    settings: AppSettings,
):
    # Admin only: opens a 24 h window of payload capture, or closes it.
    app = await service.set_debug(user, instance_id, app_id, body.enabled)
    return _app_out(app, settings.tzinfo)


@router.delete(
    "/{instance_id}/apps/{app_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_app(instance_id: DbId, app_id: DbId, user: CurrentUser, service: Apps):
    # The app's API keys are deleted with it (ON DELETE CASCADE).
    await service.delete_app(user, instance_id, app_id)


# ----------------------------------------------------------------- api keys


@router.get(
    "/{instance_id}/apps/{app_id}/api-keys", response_model=list[ApiKeyResponse]
)
async def list_api_keys(
    instance_id: DbId,
    app_id: DbId,
    user: CurrentUser,
    service: ApiKeys,
    settings: AppSettings,
):
    keys = await service.list_keys(user, instance_id, app_id)
    return [_api_key_out(key, settings.tzinfo) for key in keys]


@router.post(
    "/{instance_id}/apps/{app_id}/api-keys",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiKeyCreatedResponse,
)
async def create_api_key(
    instance_id: DbId,
    app_id: DbId,
    user: CurrentUser,
    service: ApiKeys,
    settings: AppSettings,
    response: Response,
    body: ApiKeyCreate | None = None,
):
    raw_key, key = await service.create_key(
        user,
        instance_id,
        app_id,
        expires_at=body.expires_at if body else None,
        copy_permissions_from=body.copy_permissions_from if body else None,
    )
    # The response carries a secret: no proxy or client cache may keep it.
    response.headers["Cache-Control"] = "no-store"
    return {**_api_key_out(key, settings.tzinfo), "key": raw_key}


@router.delete(
    "/{instance_id}/apps/{app_id}/api-keys/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_api_key(
    instance_id: DbId, app_id: DbId, key_id: DbId, user: CurrentUser, service: ApiKeys
):
    # Revocation, not deletion: the key stays listed with its revoked_at date.
    await service.revoke_key(user, instance_id, app_id, key_id)


# ---------------------------------------------------------------- key rights

_PERMISSIONS_PATH = "/{instance_id}/apps/{app_id}/api-keys/{key_id}/permissions"


@router.get(_PERMISSIONS_PATH, response_model=list[PermissionResponse])
async def get_key_permissions(
    instance_id: DbId, app_id: DbId, key_id: DbId, user: CurrentUser, service: Permissions
):
    return await service.get(user, instance_id, app_id, key_id)


@router.put(_PERMISSIONS_PATH, response_model=list[PermissionResponse])
async def replace_key_permissions(
    instance_id: DbId,
    app_id: DbId,
    key_id: DbId,
    body: list[PermissionRow],
    user: CurrentUser,
    service: Permissions,
):
    # Replaces the key's whole set of rights on the allowed models.
    grants = [(row.model_id, row.rights) for row in body]
    return await service.replace(user, instance_id, app_id, key_id, grants)
