from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator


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
