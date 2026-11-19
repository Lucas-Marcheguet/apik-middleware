import asyncio
import contextlib
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from uvicorn.logging import DefaultFormatter

from config.settings import Settings
from adapters.odoo.transport import OdooLimits, make_odoo_http_client
from adapters.odoo.xmlrpc import UidCache
from adapters.sqlalchemy.call_log import SqlCallLogRepository
from adapters.sqlalchemy.database import make_engine, make_session_factory
from domain.errors import (
    Conflict,
    Forbidden,
    NotFound,
    OdooError,
    Unauthorized,
    Unavailable,
    Unprocessable,
)
from domain.network import OutboundPolicy
from services.call_recorder import CallRecorder
from services.log_maintenance import log_maintenance_loop
from routes.apps.json2 import router as json2_router
from routes.apps.me import router as app_me_router
from routes.health import router as health_router
from routes.auth import router as auth_router
from routes.sso import router as sso_router
from routes.users.api_docs import router as api_docs_router
from routes.users.apps import router as apps_router
from routes.users.catalogue import router as catalogue_router
from routes.users.instances import router as instances_router
from routes.users.logs import router as logs_router
from routes.users.members import router as members_router

_logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    engine = make_engine(settings)

    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    app.state.settings = settings
    app.state.session_factory = make_session_factory(engine)
    app.state.call_recorder = CallRecorder(
        app.state.session_factory, SqlCallLogRepository
    )
    app.state.outbound_policy = OutboundPolicy.parse(settings.odoo_allowed_hosts)
    app.state.odoo_http = make_odoo_http_client(settings, app.state.outbound_policy)
    app.state.odoo_uid_cache = UidCache()
    app.state.odoo_limits = OdooLimits.from_settings(settings)

    # Handle uvicorn colors
    handler = logging.StreamHandler()
    handler.setFormatter(
        DefaultFormatter("%(levelprefix)s %(asctime)s - %(name)s: %(message)s")
    )
    logging.basicConfig(level=settings.log_level, handlers=[handler])
    for warning in settings.production_warnings():
        _logger.warning(warning)
    _logger.debug("Application state initialized with settings and session factory.")

    maintenance = asyncio.create_task(
        log_maintenance_loop(app.state.session_factory, settings)
    )
    try:
        yield
    finally:
        maintenance.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await maintenance
    await app.state.odoo_http.aclose()
    await engine.dispose()


# FastAPI's own docs are off in every environment (spec §5.6): the apps' API
# reference is served to logged-in users only, by routes/users/api_docs.py.
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# Handlers match the error families of domain/errors.py: every subclass
# (InvalidSession, InstanceNotFound, InstanceHasApps, ...) is covered.
@app.exception_handler(Unauthorized)
async def unauthorized_handler(request: Request, exc: Unauthorized):
    headers = {"WWW-Authenticate": exc.auth_scheme} if exc.auth_scheme else None
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": exc.message},
        headers=headers,
    )


@app.exception_handler(Forbidden)
async def forbidden_handler(request: Request, exc: Forbidden):
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN, content={"detail": exc.message}
    )


@app.exception_handler(NotFound)
async def not_found_handler(request: Request, exc: NotFound):
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND, content={"detail": exc.message}
    )


@app.exception_handler(Conflict)
async def conflict_handler(request: Request, exc: Conflict):
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": exc.message, "field": exc.field},
    )


@app.exception_handler(Unavailable)
async def unavailable_handler(request: Request, exc: Unavailable):
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content={"detail": exc.message}
    )


@app.exception_handler(Unprocessable)
async def unprocessable_handler(request: Request, exc: Unprocessable):
    # Same body shape as validation_handler below.
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": "Missing or invalid fields",
            "missing_fields": [],
            "invalid_fields": [{"field": exc.field, "message": exc.message}],
        },
    )


@app.exception_handler(OdooError)
async def odoo_error_handler(request: Request, exc: OdooError):
    return JSONResponse(
        status_code=exc.gateway_status, content={"detail": exc.message}
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    """Readable 422: list missing fields and invalid fields separately.

    Unlike FastAPI's default body, the submitted values ("input") are never
    echoed back, so a password can't leak into a response or a client log.
    """
    missing, invalid = [], []
    for error in exc.errors():
        # loc is e.g. ("body", "email"), ("query", "page") or ("body",) when
        # the whole body is absent.
        source, *path = error["loc"]
        field = ".".join(str(part) for part in path) or str(source)
        if error["type"] == "missing":
            missing.append(field)
        else:
            invalid.append({"field": field, "message": error["msg"]})
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "detail": "Missing or invalid fields",
            "missing_fields": missing,
            "invalid_fields": invalid,
        },
    )


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start_time
    # Orchestrator probes are frequent: keep them out of the INFO log.
    level = logging.DEBUG if request.url.path.startswith("/health") else logging.INFO
    _logger.log(
        level,
        f"{request.method} {request.url.path} {response.status_code} {duration:.3f}s",
    )
    return response


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(sso_router)
app.include_router(instances_router)
app.include_router(catalogue_router)
app.include_router(members_router)
app.include_router(logs_router)
app.include_router(apps_router)
app.include_router(app_me_router)
app.include_router(json2_router)
app.include_router(api_docs_router)
