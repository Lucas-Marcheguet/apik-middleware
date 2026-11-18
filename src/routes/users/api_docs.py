"""The private API reference for app developers (spec §5.6): logged-in users
only. FastAPI's own docs are switched off in main.py."""

from typing import Annotated

from fastapi import APIRouter, Depends

from config.settings import Settings
from domain.user import User
from services import get_current_user, get_settings
from services.json2_reference import build_json2_reference

router = APIRouter(prefix="/api-docs", tags=["api-docs"])

CurrentUser = Annotated[User, Depends(get_current_user)]
AppSettings = Annotated[Settings, Depends(get_settings)]


@router.get("/json-2")
async def json2_reference(user: CurrentUser, settings: AppSettings) -> dict:
    """The OpenAPI 3.1 document of the apps' JSON-2 endpoint, with this
    deployment's limits. No `servers`: the client sets them."""
    return build_json2_reference(
        max_request_bytes=settings.json2_max_request_bytes,
        payload_retention_days=settings.log_payload_retention_days,
    )
