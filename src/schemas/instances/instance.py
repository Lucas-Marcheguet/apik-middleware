from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_serializer, model_validator

from domain.access import Role
from domain.instance import ApiType
from schemas.common import PartialUpdate, RequestModel

URL_PATTERN = r"^https?://\S+$"
LOGIN_REQUIRED = "odoo_login is required when api_type is xmlrpc"


class InstanceCreate(RequestModel):
    name: str = Field(min_length=1)
    odoo_db: str = Field(min_length=1)
    url: str = Field(pattern=URL_PATTERN)
    api_type: ApiType
    api_key: str = Field(min_length=1)
    odoo_login: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def login_required_for_xmlrpc(self) -> "InstanceCreate":
        if self.api_type == ApiType.XMLRPC and self.odoo_login is None:
            raise ValueError(LOGIN_REQUIRED)
        return self


class InstanceUpdate(PartialUpdate):
    name: str | None = Field(default=None, min_length=1)
    odoo_db: str | None = Field(default=None, min_length=1)
    url: str | None = Field(default=None, pattern=URL_PATTERN)
    api_type: ApiType | None = None
    api_key: str | None = Field(default=None, min_length=1)
    odoo_login: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def login_required_for_xmlrpc(self) -> "InstanceUpdate":
        if self.api_type == ApiType.XMLRPC and "odoo_login" not in self.model_fields_set:
            raise ValueError(LOGIN_REQUIRED)
        return self


class InstanceResponse(BaseModel):
    # api_key is write-only: never sent back to clients.
    id: int
    name: str
    odoo_db: str
    url: str
    api_type: ApiType
    # The caller's role on this instance: "admin" or "member".
    role: Role
    # Admin-only: the key is absent from the body for members.
    odoo_login: str | None = None
    models_synced_at: datetime | None
    models_sync_error: str | None

    @model_serializer(mode="wrap")
    def hide_login_from_members(self, handler) -> dict[str, Any]:
        data = handler(self)
        if self.role != Role.ADMIN:
            data.pop("odoo_login", None)
        return data
