"""Routes for apps, authenticated with `X-API-Key`."""

from typing import Annotated

from fastapi import APIRouter, Depends

from domain.app import App
from schemas.instances.app import AppResponse
from services import get_current_app

router = APIRouter(prefix="/app", tags=["app"])

CurrentApp = Annotated[App, Depends(get_current_app)]


@router.get("/me", response_model=AppResponse)
async def me(current_app: CurrentApp):
    """The app the API key belongs to: lets an app check its key works."""
    return current_app
