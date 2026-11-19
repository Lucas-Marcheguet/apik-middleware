"""Liveness and readiness probes: public, no data, no version string."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def health() -> dict:
    """The process is up. Does not touch the database."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(session: Annotated[AsyncSession, Depends(get_session)]):
    """The database answers `SELECT 1`; 503 otherwise."""
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ready"}
