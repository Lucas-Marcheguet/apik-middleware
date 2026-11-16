"""The public JSON-2 endpoint: apps call it with their API key and it relays
authorized calls to Odoo. Every error here is in the Odoo JSON-2 shape
(`name`, `message`, `arguments`, `context`), never the `{"detail"}` shapes of
the user-facing API."""

import json
import time
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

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
from services import get_app_auth_service, get_gateway_service
from services.api_key import AppAuthService, AppCaller
from services.gateway import GatewayService

router = APIRouter(prefix="/json/2", tags=["json2"])


class BodyError(Exception):
    """The request body is not a valid JSON-2 body."""


@dataclass
class CallRecord:
    """What the Lot 5 hook knows about one call, whatever its outcome."""

    started_at: float
    caller: AppCaller | None = None
    status: int = 500
    model: str = ""
    method: str = ""
    ids: list[int] | None = None
    params: dict[str, Any] | None = None
    raw_request: bytes = b""
    response_body: bytes = b""


def _record_call(record: CallRecord) -> None:
    """Lot 5 hook: called once per request, for every outcome (unexpected
    exceptions included, with status 500). A no-op for now."""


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


def _parse_body(raw: bytes) -> tuple[list[int] | None, dict | None, dict[str, Any]]:
    """The `ids`, the `context` and the named parameters of a body."""
    try:
        body = json.loads(raw) if raw.strip() else {}
    except ValueError:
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


@router.post("/{model}/{method}")
async def call_odoo(
    model: str,
    method: str,
    request: Request,
    auth: Annotated[AppAuthService, Depends(get_app_auth_service)],
    gateway: Annotated[GatewayService, Depends(get_gateway_service)],
):
    """Relay a call to the app's Odoo instance, in the Odoo JSON-2 shape."""
    record = CallRecord(started_at=time.monotonic(), model=model, method=method)
    try:
        record.raw_request = await request.body()
        try:
            raw_key = request.headers.get("X-API-Key")
            if not raw_key:
                raise InvalidApiKey("Missing API key")
            # `resolve`, not `authenticate`: the gateway trusts this caller, and
            # the call log needs it even when the app is disabled.
            record.caller = await auth.resolve(raw_key)
            ids, context, params = _parse_body(record.raw_request)
            record.ids, record.params = ids, params
            result = await gateway.call(
                record.caller, model, method, ids, params, context
            )
            response = JSONResponse(jsonable_encoder(result))
        except Exception as exc:
            response = _error_response(exc)
            if response is None:
                raise
        record.status = response.status_code
        record.response_body = bytes(response.body)
        return response
    finally:
        _record_call(record)
