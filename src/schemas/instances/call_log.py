from datetime import datetime

from pydantic import BaseModel


class CallLogResponse(BaseModel):
    """A list row: metadata only, never the bodies."""

    id: int
    created_at: datetime
    instance_id: int
    instance_name: str
    app_id: int
    api_key_id: int
    app_name: str
    key_prefix: str
    model: str
    method: str
    status: int
    duration_ms: int
    ids_count: int | None = None
    param_names: list[str] | None = None
    request_bytes: int
    response_bytes: int
    error_name: str | None = None
    error_message: str | None = None
    has_payload: bool


class CallLogDetailResponse(CallLogResponse):
    # Only for admins, and only when the bodies were kept.
    request_body: str | None = None
    response_body: str | None = None
    request_truncated: bool | None = None
    response_truncated: bool | None = None


class CallLogPageResponse(BaseModel):
    items: list[CallLogResponse]
    next_cursor: str | None = None
    count: int
    count_capped: bool
