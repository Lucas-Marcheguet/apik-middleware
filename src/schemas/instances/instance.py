from pydantic import BaseModel, Field

from domain.access import Role
from domain.instance import ApiType
from schemas.common import PartialUpdate, RequestModel

URL_PATTERN = r"^https?://\S+$"


class InstanceCreate(RequestModel):
    name: str = Field(min_length=1)
    odoo_db: str = Field(min_length=1)
    url: str = Field(pattern=URL_PATTERN)
    api_type: ApiType
    api_key: str = Field(min_length=1)


class InstanceUpdate(PartialUpdate):
    name: str | None = Field(default=None, min_length=1)
    odoo_db: str | None = Field(default=None, min_length=1)
    url: str | None = Field(default=None, pattern=URL_PATTERN)
    api_type: ApiType | None = None
    api_key: str | None = Field(default=None, min_length=1)


class InstanceResponse(BaseModel):
    # api_key is write-only: never sent back to clients.
    id: int
    name: str
    odoo_db: str
    url: str
    api_type: ApiType
    # The caller's role on this instance: "admin" or "member".
    role: Role
