from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

ERROR_MESSAGE_MAX = 500
PAYLOAD_MAX_BYTES = 1024 * 1024
PAGE_SIZE = 50
COUNT_CAP = 10_000
STATS_MAX_RANGE = timedelta(days=31)
STATS_HOURLY_MAX = timedelta(hours=48)  # hour buckets up to this, day above
TOP_ERRORS = 5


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


@dataclass
class CallLogEntry(CallRecord):
    """A stored entry. `payload` is only filled by `get`."""

    id: int
    has_payload: bool
    instance_name: str
    payload: CallPayload | None = None


@dataclass(frozen=True)
class LogScope:
    """What a user may see, built per request from their roles."""

    admin_instance_ids: frozenset[int]  # instances where the user is admin
    # Apps the user is a member of, on instances where they are not admin.
    member_app_ids: frozenset[int]

    def is_empty(self) -> bool:
        return not self.admin_instance_ids and not self.member_app_ids


@dataclass
class LogFilters:
    # Always applied. An empty scope matches nothing, never "no restriction".
    scope: LogScope
    date_from: datetime  # inclusive
    date_to: datetime  # exclusive
    # Narrows the scope (AND); ids outside it just match no row.
    instance_ids: list[int] | None = None
    app_id: int | None = None
    api_key_id: int | None = None
    model: str | None = None
    method: str | None = None
    outcome: Literal["success", "error"] | None = None
    status: int | None = None
    q: str | None = None


@dataclass
class LogPage:
    items: list[CallLogEntry]
    next_cursor: str | None
    count: int  # capped at COUNT_CAP
    count_capped: bool


@dataclass
class LogBucket:
    start: datetime
    success: int
    error: int


@dataclass
class LogStats:
    count: int
    error_count: int
    p50_duration_ms: int | None  # None when there is no row
    bucket: Literal["hour", "day"]
    buckets: list[LogBucket]  # every bucket of the range, ascending
    top_errors: list[tuple[str, int]]  # (error_name, count), errors only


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

    async def search(
        self, filters: LogFilters, cursor: str | None, limit: int = PAGE_SIZE
    ) -> LogPage:
        """Newest first (keyset on created_at, id). A malformed cursor raises
        InvalidCursor. The count ignores the cursor."""
        ...

    async def get(self, log_id: int) -> CallLogEntry | None:
        """One entry, payload included. Visibility is the caller's job."""
        ...

    def stream(self, filters: LogFilters) -> AsyncIterator[CallLogEntry]:
        """Every matching entry, newest first, read with a server-side cursor."""
        ...

    async def stats(
        self, filters: LogFilters, bucket: Literal["hour", "day"], tz: str
    ) -> LogStats:
        """Same scope and filters as `search`. Buckets are aligned on `tz`
        (an IANA name) and cover the whole range, empty ones included."""
        ...
