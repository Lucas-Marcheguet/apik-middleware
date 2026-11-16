from datetime import datetime

from pydantic import BaseModel, Field

from domain.catalogue import ModelSource
from schemas.common import RequestModel


class ModelCreate(RequestModel):
    model: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$")
    name: str | None = Field(default=None, min_length=1)


class ModelResponse(BaseModel):
    id: int
    model: str
    name: str | None
    source: ModelSource
    is_available: bool
    is_allowed: bool


class SyncResponse(BaseModel):
    added: int
    updated: int
    unavailable: int
    total: int
    synced_at: datetime
