from datetime import datetime

from pydantic import BaseModel, Field

from domain.catalogue import ModelSource
from schemas.common import DbId, RequestModel


class ModelCreate(RequestModel):
    model: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$")
    name: str | None = Field(default=None, min_length=1)


class ModelAllowedUpdate(RequestModel):
    model_ids: list[DbId] = Field(min_length=1)
    allowed: bool


class ModelAllowedResponse(BaseModel):
    updated: int


class ModelResponse(BaseModel):
    id: int
    model: str
    name: str | None
    source: ModelSource
    is_available: bool
    is_allowed: bool
    # Number of keys with rights on the model: admins only, null for members.
    key_count: int | None = None


class SyncResponse(BaseModel):
    added: int
    updated: int
    unavailable: int
    total: int
    synced_at: datetime
