"""Model catalogue of an instance, for authenticated users (bearer session)."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, status

from routes.users.instances import AppSettings, CurrentUser
from schemas.common import DbId
from schemas.instances.catalogue import (
    ModelAllowedResponse,
    ModelAllowedUpdate,
    ModelCreate,
    ModelResponse,
    SyncResponse,
)
from services import get_catalogue_service
from services.catalogue import CatalogueService

router = APIRouter(prefix="/instances", tags=["models"])

Catalogue = Annotated[CatalogueService, Depends(get_catalogue_service)]


@router.get("/{instance_id}/models", response_model=list[ModelResponse])
async def list_models(instance_id: DbId, user: CurrentUser, service: Catalogue):
    entries = await service.list_models(user, instance_id)
    return [{**asdict(entry), "key_count": count} for entry, count in entries]


@router.patch("/{instance_id}/models/allowed", response_model=ModelAllowedResponse)
async def set_models_allowed(
    instance_id: DbId, body: ModelAllowedUpdate, user: CurrentUser, service: Catalogue
):
    updated = await service.set_allowed(user, instance_id, body.model_ids, body.allowed)
    return {"updated": updated}


@router.post("/{instance_id}/models/sync", response_model=SyncResponse)
async def sync_models(
    instance_id: DbId, user: CurrentUser, service: Catalogue, settings: AppSettings
):
    result = await service.sync(user, instance_id)
    return {**asdict(result), "synced_at": result.synced_at.astimezone(settings.tzinfo)}


@router.post(
    "/{instance_id}/models",
    status_code=status.HTTP_201_CREATED,
    response_model=ModelResponse,
)
async def add_model(
    instance_id: DbId, body: ModelCreate, user: CurrentUser, service: Catalogue
):
    return await service.add_model(user, instance_id, body.model, body.name)


@router.delete(
    "/{instance_id}/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_model(
    instance_id: DbId, model_id: DbId, user: CurrentUser, service: Catalogue
):
    await service.delete_model(user, instance_id, model_id)
