"""Apps across all instances, for authenticated users (bearer session).

Unrelated to `GET /app/me`, which is the API-key side (routes/apps/me.py).
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from domain.user import User
from schemas.instances.app import AppResponse
from services import get_app_service, get_current_user
from services.instance import AppService

router = APIRouter(prefix="/apps", tags=["apps"])


@router.get("", response_model=list[AppResponse])
async def list_visible_apps(
    user: Annotated[User, Depends(get_current_user)],
    service: Annotated[AppService, Depends(get_app_service)],
):
    """Every app the user can see: all apps of the instances they administer,
    plus the apps they are a member of. Ordered by instance, then name."""
    return await service.list_visible_apps(user)
