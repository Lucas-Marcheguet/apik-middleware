"""JSON-2 adapter for Odoo 19 (spec §5.2): one bearer-authenticated POST per call."""

from typing import Any

import httpx

from adapters.odoo.transport import odoo_post
from domain.errors import OdooAuthFailed, OdooCallError, OdooUnreachable
from domain.instance import Instance
from domain.odoo import OdooModelInfo


class Json2OdooClient:
    def __init__(self, instance: Instance, http: httpx.AsyncClient):
        self._instance = instance
        self._http = http

    async def _post(self, model: str, method: str, body: dict[str, Any]) -> Any:
        inst = self._instance
        response = await odoo_post(
            self._http,
            f"{inst.url.rstrip('/')}/json/2/{model}/{method}",
            json=body,
            headers={
                "Authorization": f"bearer {inst.api_key}",
                "X-Odoo-Database": inst.odoo_db,
                "Content-Type": "application/json",
            },
        )
        status = response.status_code
        if status == 401:
            raise OdooAuthFailed()
        try:
            payload = response.json()
        except ValueError:
            payload = None
            decoded = False
        else:
            decoded = True
        if status == 200:
            if not decoded:
                raise OdooUnreachable("Unexpected answer from Odoo (not JSON)")
            return payload
        if (
            status >= 400
            and isinstance(payload, dict)
            and isinstance(payload.get("name"), str)
            and isinstance(payload.get("message"), str)
        ):
            # `debug` (a server traceback) is deliberately never relayed.
            arguments = payload.get("arguments")
            context = payload.get("context")
            raise OdooCallError(
                status,
                payload["name"],
                payload["message"],
                arguments if isinstance(arguments, list) else None,
                context if isinstance(context, dict) else None,
            )
        raise OdooUnreachable(f"Unexpected answer from Odoo (HTTP {status})")

    async def list_models(self) -> list[OdooModelInfo]:
        rows = await self._post(
            "ir.model", "search_read", {"domain": [], "fields": ["model", "name"]}
        )
        return [
            OdooModelInfo(
                model=row["model"],
                name=row["name"] if isinstance(row["name"], str) else "",
            )
            for row in rows
        ]

    async def call(
        self,
        model: str,
        method: str,
        ids: list[int] | None,
        params: dict[str, Any],
        context: dict[str, Any] | None,
    ) -> Any:
        body = {**params}
        if ids is not None:
            body["ids"] = ids
        if context is not None:
            body["context"] = context
        return await self._post(model, method, body)
