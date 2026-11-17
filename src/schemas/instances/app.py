from datetime import datetime

from pydantic import BaseModel, Field

from schemas.common import PartialUpdate, RequestModel


class AppCreate(RequestModel):
    name: str = Field(min_length=1)
    is_active: bool = True


class AppUpdate(PartialUpdate):
    name: str | None = Field(default=None, min_length=1)
    is_active: bool | None = None


class AppDebugUpdate(RequestModel):
    enabled: bool


class AppResponse(BaseModel):
    id: int
    instance_id: int
    name: str
    is_active: bool
    debug_until: datetime | None = None
