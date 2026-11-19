from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Postgres int4 primary keys: larger values would be a DB error (500), not a 422.
DbId = Annotated[int, Field(ge=1, le=2**31 - 1)]

# Log ids are bigint.
LogId = Annotated[int, Field(ge=1, le=2**63 - 1)]


class RequestModel(BaseModel):
    # Unknown fields are rejected (e.g. a typo like "api_tpye" is reported
    # instead of being silently ignored).
    model_config = ConfigDict(extra="forbid")


class PartialUpdate(RequestModel):
    """Base of PATCH bodies: omitted fields are left unchanged, but an explicit
    `null` is rejected (none of the updatable columns is nullable)."""

    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value: Any) -> Any:
        # Only runs on values actually sent: defaults are not validated.
        if value is None:
            raise ValueError("cannot be null")
        return value
