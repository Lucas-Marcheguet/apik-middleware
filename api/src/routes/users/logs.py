"""Global call logs: browse, detail, CSV export (bearer session)."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime

from config.settings import Settings
from domain.call_log import CallLogEntry, LogFilters, LogScope
from domain.user import User
from schemas.common import DbId, LogId
from schemas.instances.call_log import (
    CallLogDetailResponse,
    CallLogPageResponse,
    LogStatsResponse,
)
from services import get_call_log_service, get_current_user, get_settings
from services.call_logs import CallLogService

router = APIRouter(prefix="/logs", tags=["logs"])

CurrentUser = Annotated[User, Depends(get_current_user)]
Logs = Annotated[CallLogService, Depends(get_call_log_service)]
AppSettings = Annotated[Settings, Depends(get_settings)]
DEFAULT_RANGE = timedelta(days=7)


class LogQuery:
    """The filters shared by the list and the export."""

    def __init__(
        self,
        instance_id: Annotated[list[DbId] | None, Query(max_length=100)] = None,
        app_id: DbId | None = None,
        api_key_id: DbId | None = None,
        model: Annotated[str | None, Query(max_length=200)] = None,
        method: Annotated[str | None, Query(max_length=200)] = None,
        outcome: Literal["success", "error"] | None = None,
        status: Annotated[int | None, Query(ge=100, le=599)] = None,
        date_from: Annotated[AwareDatetime | None, Query(alias="from")] = None,
        date_to: Annotated[AwareDatetime | None, Query(alias="to")] = None,
        q: Annotated[str | None, Query(max_length=200)] = None,
    ):
        date_to = date_to or datetime.now(timezone.utc)
        self.filters = LogFilters(
            scope=LogScope(frozenset(), frozenset()),  # set by the service
            instance_ids=instance_id,
            date_from=date_from or date_to - DEFAULT_RANGE,
            date_to=date_to,
            app_id=app_id,
            api_key_id=api_key_id,
            model=model,
            method=method,
            outcome=outcome,
            status=status,
            q=q,
        )


Filters = Annotated[LogQuery, Depends()]


def _entry_out(entry: CallLogEntry, tz: ZoneInfo) -> dict:
    """Dates in APP_TIMEZONE; the bodies only when the service kept them."""
    data = asdict(entry)
    payload = data.pop("payload")
    data["created_at"] = entry.created_at.astimezone(tz)
    if payload is not None:
        data.update(payload)
    return data


@router.get("", response_model=CallLogPageResponse)
async def list_logs(
    query: Filters,
    user: CurrentUser,
    service: Logs,
    settings: AppSettings,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
):
    page = await service.search(user, query.filters, cursor)
    return {
        "items": [_entry_out(entry, settings.tzinfo) for entry in page.items],
        "next_cursor": page.next_cursor,
        "count": page.count,
        "count_capped": page.count_capped,
    }


# Declared before /{log_id}, which would otherwise capture "export".
@router.get("/export")
async def export_logs(
    query: Filters, user: CurrentUser, service: Logs, settings: AppSettings
):
    tz = settings.tzinfo
    filters = query.filters
    lines = await service.export(user, filters, tz)
    filename = (
        "logs-"
        f"{filters.date_from.astimezone(tz).date().isoformat()}-"
        f"{filters.date_to.astimezone(tz).date().isoformat()}.csv"
    )
    return StreamingResponse(
        lines,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/stats", response_model=LogStatsResponse)
async def log_stats(
    query: Filters, user: CurrentUser, service: Logs, settings: AppSettings
):
    tz = settings.tzinfo
    stats = await service.stats(user, query.filters, settings.timezone)
    return {
        "count": stats.count,
        "error_count": stats.error_count,
        "p50_duration_ms": stats.p50_duration_ms,
        "bucket": stats.bucket,
        "buckets": [
            {"start": b.start.astimezone(tz), "success": b.success, "error": b.error}
            for b in stats.buckets
        ],
        "top_errors": [{"error_name": n, "count": c} for n, c in stats.top_errors],
    }


@router.get("/{log_id}", response_model=CallLogDetailResponse)
async def get_log(
    log_id: LogId,
    user: CurrentUser,
    service: Logs,
    settings: AppSettings,
):
    return _entry_out(await service.get(user, log_id), settings.tzinfo)
