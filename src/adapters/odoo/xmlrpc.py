"""XML-RPC adapter for Odoo <= 18 (spec §5.2): authenticate once, then execute_kw."""

import asyncio
import hashlib
import re
import xmlrpc.client
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import Any

import httpx

from adapters.odoo.rows import model_infos
from adapters.odoo.transport import OdooLimits, odoo_post
from domain.errors import (
    InstanceMisconfigured,
    OdooAuthFailed,
    OdooCallError,
    OdooError,
    OdooUnreachable,
)
from domain.instance import Instance
from domain.odoo import OdooModelInfo

_CLASS_LINE = re.compile(r"^([\w.]+): (.*)$", re.MULTILINE)
# faultCode values of odoo/addons/base/controllers/rpc.py (to be verified, Task 7).
_FAULT_CODE_CLASSES = {
    2: "odoo.exceptions.UserError",
    3: "odoo.exceptions.AccessDenied",
    4: "odoo.exceptions.AccessError",
}
_STATUS_BY_CLASS = {
    "AccessError": 403,
    "MissingError": 404,
    "UserError": 422,
    "ValidationError": 422,
}

_MAX_MESSAGE = 1000

# Spec §5.2 amendment: on Odoo <= 18 parameter names vary per model, so the main
# parameters of the mapped methods are sent positionally.
POSITIONAL_PARAMS: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "create": ("vals_list",), "write": ("vals",), "read": ("fields",),
    "search": ("domain",), "search_read": ("domain",), "search_count": ("domain",),
    "read_group": ("domain",), "name_search": ("name", "domain"),
    "fields_get": (), "unlink": (),
})

_Key = tuple[int, str]  # (instance id, sha256 of url, db, login and api key)


class UidCache:
    """Caches the authenticated uid per instance and credentials."""

    def __init__(self) -> None:
        self._uids: dict[_Key, int] = {}
        self._locks: dict[_Key, asyncio.Lock] = {}

    @staticmethod
    def _key(instance: Instance) -> _Key:
        # Only a hash of the credentials is kept: no plaintext secret in the cache.
        material = "\0".join(
            (
                instance.url,
                instance.odoo_db,
                instance.odoo_login or "",
                instance.api_key,
            )
        )
        return (instance.id, hashlib.sha256(material.encode()).hexdigest())

    async def get(
        self, instance: Instance, authenticate: Callable[[], Awaitable[int]]
    ) -> int:
        key = self._key(instance)
        if key in self._uids:
            return self._uids[key]
        # One lock per key: concurrent first calls authenticate once, and a slow
        # instance never blocks another.
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._uids:
                return self._uids[key]
            uid = await authenticate()
            for other in [k for k in self._uids if k[0] == key[0] and k != key]:
                del self._uids[other]
            for other in [k for k in self._locks if k[0] == key[0] and k != key]:
                if not self._locks[other].locked():
                    del self._locks[other]
            self._uids[key] = uid
            return uid

    def invalidate(self, instance: Instance) -> None:
        self._uids.pop(self._key(instance), None)


def split_args(
    method: str, ids: list[int] | None, params: dict[str, Any]
) -> tuple[list, dict[str, Any]]:
    """Split params into positional args and kwargs for execute_kw."""
    args: list = [ids] if ids is not None else []
    remaining = dict(params)
    for name in POSITIONAL_PARAMS.get(method, ()):
        if name not in remaining:
            break
        args.append(remaining.pop(name))
    return args, remaining


def fault_to_error(fault: xmlrpc.client.Fault) -> OdooError:
    """Map an XML-RPC fault to an OdooError (spec §8). The traceback is never relayed."""
    text = str(fault.faultString)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    last_line = lines[-1] if lines else ""
    code = fault.faultCode
    if code in _FAULT_CODE_CLASSES:
        name = _FAULT_CODE_CLASSES[code]
        message = " ".join(lines)[:_MAX_MESSAGE]
    elif matches := _CLASS_LINE.findall(text):
        name, message = matches[-1]
    else:
        name, message = "Fault", last_line
    short = name.rsplit(".", 1)[-1]
    if short == "AccessDenied":
        return OdooAuthFailed()
    return OdooCallError(_STATUS_BY_CLASS.get(short, 500), name, message)


class XmlRpcOdooClient:
    def __init__(
        self,
        instance: Instance,
        http: httpx.AsyncClient,
        uids: UidCache,
        limits: OdooLimits,
    ):
        self._instance = instance
        self._http = http
        self._uids = uids
        self._limits = limits

    async def _rpc(self, service: str, method: str, args: tuple) -> Any:
        try:
            body = xmlrpc.client.dumps(args, method, allow_none=True)
        except (OverflowError, TypeError) as exc:
            raise OdooCallError(422, "apik_middleware.ValidationError", str(exc)) from exc
        url = f"{self._instance.url.rstrip('/')}/xmlrpc/2/{service}"
        response = await odoo_post(
            self._http,
            url,
            self._limits,
            content=body,
            headers={"Content-Type": "text/xml"},
        )
        if response.status_code != 200:
            raise OdooUnreachable(
                f"Unexpected answer from Odoo (HTTP {response.status_code})"
            )
        try:
            params, _ = xmlrpc.client.loads(response.content)
        except xmlrpc.client.Fault as fault:
            raise fault_to_error(fault) from None
        except Exception as exc:
            raise OdooUnreachable("Unexpected answer from Odoo (not XML-RPC)") from exc
        return params[0] if params else None

    async def _authenticate(self) -> int:
        inst = self._instance
        uid = await self._rpc(
            "common", "authenticate", (inst.odoo_db, inst.odoo_login, inst.api_key, {})
        )
        # bool is an int subclass: `False` means rejected credentials.
        if not isinstance(uid, int) or isinstance(uid, bool):
            raise OdooAuthFailed()
        return uid

    async def _execute_kw(
        self, model: str, method: str, args: list, kwargs: dict[str, Any]
    ) -> Any:
        inst = self._instance
        if inst.odoo_login is None:
            raise InstanceMisconfigured()
        for attempt in (1, 2):
            uid = await self._uids.get(inst, self._authenticate)
            try:
                return await self._rpc(
                    "object",
                    "execute_kw",
                    (inst.odoo_db, uid, inst.api_key, model, method, args, kwargs),
                )
            except OdooAuthFailed:
                # Stale uid or revoked key: re-authenticate once, then give up.
                self._uids.invalidate(inst)
                if attempt == 2:
                    raise

    async def list_models(self) -> list[OdooModelInfo]:
        rows = await self._execute_kw(
            "ir.model", "search_read", [[]], {"fields": ["model", "name"]}
        )
        return model_infos(rows)

    async def call(
        self,
        model: str,
        method: str,
        ids: list[int] | None,
        params: dict[str, Any],
        context: dict[str, Any] | None,
    ) -> Any:
        args, kwargs = split_args(method, ids, params)
        if context is not None:
            kwargs["context"] = context
        return await self._execute_kw(model, method, args, kwargs)
