from datetime import datetime, timezone

from pydantic import AwareDatetime, BaseModel, field_validator

from schemas.common import DbId, RequestModel


class ApiKeyCreate(RequestModel):
    # Omitted = never expires. A timezone is required ("...Z" or "+01:00"):
    # a naive datetime would be ambiguous.
    expires_at: AwareDatetime | None = None
    # Start with a copy of the rights of this key (same app, revoked or not).
    copy_permissions_from: DbId | None = None

    @field_validator("expires_at")
    @classmethod
    def in_the_future(cls, value: datetime | None) -> datetime | None:
        if value is not None and value <= datetime.now(timezone.utc):
            raise ValueError("must be in the future")
        return value


class ApiKeyResponse(BaseModel):
    id: int
    app_id: int
    prefix: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreatedResponse(ApiKeyResponse):
    # The raw key: returned once, at creation. It cannot be retrieved later.
    key: str
