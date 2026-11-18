"""The public JSON-2 endpoint: apps call it with their API key and it relays
authorized calls to Odoo. Every error here is in the Odoo JSON-2 shape
(`name`, `message`, `arguments`, `context`), never the `{"detail"}` shapes of
the user-facing API."""

import json
import logging
import time
import uuid
from typing import Annotated, Any

from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from config.settings import Settings

from domain.errors import (
    AppDisabled,
    GatewayDenied,
    InstanceMisconfigured,
    InvalidApiKey,
    OdooAuthFailed,
    OdooCallError,
    OdooTimeout,
    OdooUnreachable,
)
from domain.call_log import (
    ERROR_MESSAGE_MAX,
    CallPayload,
    CallRecord,
    truncate_body,
)
from services import (
    get_app_auth_service,
    get_call_recorder,
    get_gateway_service,
    get_settings,
)
from services.api_key import AppAuthService, AppCaller
from services.call_recorder import CallRecorder
from services.gateway import GatewayService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/app/{app_uuid}/json/2", tags=["json2"])


class BodyError(Exception):
    """The request body is not a valid JSON-2 body."""


class RequestTooLarge(Exception):
    """The request body is larger than `json2_max_request_bytes`."""

    def __init__(self, cap: int, received: bytes) -> None:
        super().__init__(f"Request body exceeds {cap} bytes")
        self.received = received


def _error(
    status: int,
    name: str,
    message: str,
    arguments: list | None = None,
    context: dict | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "name": name,
            "message": message,
            "arguments": arguments or [message],
            "context": context or {},
        },
    )


async def _read_body(request: Request, cap: int) -> bytes:
    """The request body, read incrementally: stops as soon as it exceeds `cap`
    bytes (or at once when Content-Length announces more)."""
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > cap:
        raise RequestTooLarge(cap, b"")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > cap:
            raise RequestTooLarge(cap, bytes(body))
    return bytes(body)


def _parse_body(raw: bytes) -> tuple[list[int] | None, dict | None, dict[str, Any]]:
    """The `ids`, the `context` and the named parameters of a body."""
    try:
        body = json.loads(raw) if raw.strip() else {}
    except (ValueError, RecursionError):
        # RecursionError: nesting too deep for the decoder.
        raise BodyError("Body must be a JSON object") from None
    if not isinstance(body, dict):
        raise BodyError("Body must be a JSON object")
    params = dict(body)
    ids = params.pop("ids", None)
    if "ids" in body and (
        not isinstance(ids, list) or any(type(i) is not int for i in ids)
    ):
        raise BodyError("ids must be a list of integers")
    context = params.pop("context", None)
    if "context" in body and not isinstance(context, dict):
        raise BodyError("context must be an object")
    return ids, context, params


def _error_response(exc: Exception) -> JSONResponse | None:
    """The JSON-2 error of an expected exception (spec §5.4), None otherwise."""
    if isinstance(exc, InvalidApiKey):
        return _error(401, "apik_middleware.InvalidApiKey", exc.message)
    if isinstance(exc, AppDisabled):
        return _error(403, "apik_middleware.AppDisabled", exc.message)
    if isinstance(exc, GatewayDenied):
        return _error(403, "apik_middleware.AccessDenied", exc.message)
    if isinstance(exc, BodyError):
        return _error(422, "apik_middleware.ValidationError", str(exc))
    if isinstance(exc, RequestTooLarge):
        return _error(413, "apik_middleware.RequestTooLarge", str(exc))
    # OdooCallError is an OdooError: it must come before the other Odoo errors.
    if isinstance(exc, OdooCallError):
        return _error(exc.status, exc.name, exc.message, exc.arguments, exc.context)
    if isinstance(exc, OdooUnreachable):
        return _error(502, "apik_middleware.OdooUnreachable", exc.message)
    if isinstance(exc, OdooTimeout):
        return _error(504, "apik_middleware.OdooTimeout", exc.message)
    if isinstance(exc, InstanceMisconfigured):
        return _error(502, "apik_middleware.InstanceMisconfigured", exc.message)
    if isinstance(exc, OdooAuthFailed):
        return _error(502, "apik_middleware.InstanceAuthFailed", exc.message)
    return None


def _build_record(
    caller: AppCaller,
    created_at: datetime,
    started: float,
    model: str,
    method: str,
    status: int,
    ids: list[int] | None,
    params: dict[str, Any] | None,
    raw_request: bytes,
    response_body: bytes,
    error: tuple[str, str | None] | None,
) -> CallRecord:
    return CallRecord(
        created_at=created_at,
        instance_id=caller.app.instance_id,
        app_id=caller.app.id,
        api_key_id=caller.key.id,
        app_name=caller.app.name,
        key_prefix=caller.key.prefix,
        model=model,
        method=method,
        status=status,
        duration_ms=round((time.monotonic() - started) * 1000),
        ids_count=None if ids is None else len(ids),
        param_names=None if params is None else sorted(params),
        request_bytes=len(raw_request),
        response_bytes=len(response_body),
        error_name=error[0] if error else None,
        error_message=error[1] if error else None,
    )


def _error_of(status: int, response_body: bytes) -> tuple[str, str | None] | None:
    """The JSON-2 error `name` and capped `message` of a non-2xx response."""
    if 200 <= status < 300:
        return None
    error = json.loads(response_body)
    return error["name"], str(error["message"])[:ERROR_MESSAGE_MAX]


@router.post("/{model}/{method}")
async def call_odoo(
    app_uuid: str,
    model: str,
    method: str,
    request: Request,
    background: BackgroundTasks,
    auth: Annotated[AppAuthService, Depends(get_app_auth_service)],
    gateway: Annotated[GatewayService, Depends(get_gateway_service)],
    recorder: Annotated[CallRecorder, Depends(get_call_recorder)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    """Relay a call to the app's Odoo instance, in the Odoo JSON-2 shape."""
    created_at = datetime.now(UTC)
    started = time.monotonic()
    caller: AppCaller | None = None
    raw_request = b""
    ids: list[int] | None = None
    params: dict[str, Any] | None = None
    status = 500
    response_body = b""
    responded = False
    unexpected = False
    try:
        try:
            raw_key = request.headers.get("X-API-Key")
            if not raw_key:
                raise InvalidApiKey("Missing API key")
            # `resolve`, not `authenticate`: the gateway trusts this caller, and
            # the call log needs it even when the app is disabled.
            resolved = await auth.resolve(raw_key)
            # The key must belong to the app named in the URL. Refused like a
            # bad key, and not recorded: `caller` stays unset.
            try:
                requested = uuid.UUID(app_uuid)
            except (ValueError, AttributeError):
                raise InvalidApiKey() from None
            if resolved.app.uuid != requested:
                raise InvalidApiKey()
            caller = resolved
            # A disabled app is refused first (spec §5.4 step 1), before its
            # body is read or checked.
            if not caller.app.is_active:
                raise AppDisabled()
            try:
                raw_request = await _read_body(request, settings.json2_max_request_bytes)
            except RequestTooLarge as exc:
                raw_request = exc.received
                raise
            ids, context, params = _parse_body(raw_request)
            result = await gateway.call(caller, model, method, ids, params, context)
            response = JSONResponse(jsonable_encoder(result))
        except ClientDisconnect:
            # The app went away while sending its body: nobody to answer.
            raise
        except Exception as exc:
            response = _error_response(exc)
            if response is None:
                # Still the JSON-2 shape; the traceback goes to the server log
                # (never the body or the key), the details never to the app.
                unexpected = True
                logger.exception("Unhandled error on the JSON-2 endpoint")
                response = _error(500, "apik_middleware.InternalError", "Internal error")
        status = response.status_code
        response_body = bytes(response.body)
        responded = True
        return response
    finally:
        # The one place that decides what is recorded: every call whose key was
        # valid, whatever its outcome. A missing or invalid key has no caller.
        # Not responded means a BaseException (cancellation) or a client
        # disconnect: it propagates unchanged and is not recorded.
        if caller is not None and responded:
            try:
                error = (
                    ("apik_middleware.InternalError", None)
                    if unexpected
                    else _error_of(status, response_body)
                )
                record = _build_record(
                    caller, created_at, started, model, method, status, ids, params,
                    raw_request, response_body, error,
                )
                debug_until = caller.app.debug_until
                payload = None
                if debug_until is not None and created_at < debug_until:
                    request_text, request_cut = truncate_body(raw_request)
                    response_text, response_cut = truncate_body(response_body)
                    payload = CallPayload(
                        request_text, response_text, request_cut, response_cut
                    )
            except Exception as exc:
                # Recording must never change the response; the class only.
                logger.warning("call log preparation failed: %s", type(exc).__name__)
            else:
                background.add_task(recorder.record, record, payload)
