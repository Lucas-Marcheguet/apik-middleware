"""Authorize an app's call, in the spec's order (§5.4), then forward it to Odoo."""

from typing import Any

from domain.catalogue import CatalogueRepository
from domain.errors import AppDisabled, GatewayDenied, InvalidApiKey
from domain.instance import Instance, InstanceRepository
from domain.odoo import OdooClientFactory
from domain.permission import PermissionRepository, right_for_method

from .api_key import AppCaller


class GatewayService:
    def __init__(
        self,
        instances: InstanceRepository,
        catalogue: CatalogueRepository,
        permissions: PermissionRepository,
        odoo: OdooClientFactory,
    ):
        self.instances = instances
        self.catalogue = catalogue
        self.permissions = permissions
        self.odoo = odoo

    async def authorize(self, caller: AppCaller, model: str, method: str) -> Instance:
        """The instance to call, or the first refusal. Fails closed: nothing
        here contacts Odoo."""
        if not caller.app.is_active:
            raise AppDisabled()
        instance = await self.instances.get(caller.app.instance_id)
        if instance is None:
            raise InvalidApiKey()
        entry = await self.catalogue.get_by_model(instance.id, model)
        if entry is None or not entry.is_available:
            raise GatewayDenied(f"Model {model} is not available through the middleware")
        if not entry.is_allowed:
            raise GatewayDenied(
                f"Model {model} is not enabled for apps on this instance"
            )
        right = right_for_method(method)
        if right is None:
            raise GatewayDenied(f"Method {method} is not allowed through the middleware")
        if not await self.permissions.has_right(caller.key.id, entry.id, right):
            raise GatewayDenied(f"API key lacks the '{right}' right on model {model}")
        return instance

    async def call(
        self,
        caller: AppCaller,
        model: str,
        method: str,
        ids: list[int] | None,
        params: dict[str, Any],
        context: dict[str, Any] | None,
    ) -> Any:
        instance = await self.authorize(caller, model, method)
        # No DB transaction stays open during the Odoo call.
        await self.catalogue.release_connection()
        client = self.odoo.for_instance(instance)
        return await client.call(model, method, ids, params, context)
