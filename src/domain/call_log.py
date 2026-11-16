from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

ERROR_MESSAGE_MAX = 500
PAYLOAD_MAX_BYTES = 1024 * 1024


@dataclass
class CallRecord:
    """One call through /json/2: metadata only, never the data that transits."""

    created_at: datetime
    instance_id: int
    app_id: int
    api_key_id: int
    app_name: str
    key_prefix: str
    model: str
    method: str
    status: int
    duration_ms: int
    ids_count: int | None
    param_names: list[str] | None
    request_bytes: int
    response_bytes: int
    error_name: str | None
    error_message: str | None


@dataclass
class CallPayload:
    """The bodies of a call made during an app's debug window."""

    request_body: str
    response_body: str
    request_truncated: bool
    response_truncated: bool


def truncate_body(raw: bytes) -> tuple[str, bool]:
    """Decode a body as UTF-8 (invalid bytes replaced), capped so that the
    stored text encodes to at most PAYLOAD_MAX_BYTES.

    Returns the text and whether anything was dropped.
    """
    truncated = len(raw) > PAYLOAD_MAX_BYTES
    text = raw[:PAYLOAD_MAX_BYTES].decode("utf-8", errors="replace")
    # Each invalid byte becomes U+FFFD (3 bytes): re-cap after decoding.
    encoded = text.encode("utf-8")
    if len(encoded) > PAYLOAD_MAX_BYTES:
        text = encoded[:PAYLOAD_MAX_BYTES].decode("utf-8", errors="ignore")
        truncated = True
    return text, truncated


class CallLogRepository(Protocol):
    async def add(self, record: CallRecord, payload: CallPayload | None) -> int:
        """Insert the entry and, when there is a payload, its row, in one
        transaction. Returns the entry id."""
        ...
