from pydantic import BaseModel

from domain.permission import Right
from schemas.common import DbId, RequestModel


class PermissionRow(RequestModel):
    model_id: DbId
    rights: list[Right]


class PermissionResponse(BaseModel):
    model_id: int
    model: str
    is_available: bool
    is_allowed: bool
    rights: list[Right]
