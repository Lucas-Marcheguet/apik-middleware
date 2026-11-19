"""Odoo adapters and the factory the services use to get a client (spec §5.2)."""

import httpx
from fastapi import Request

from adapters.odoo.json2 import Json2OdooClient
from adapters.odoo.transport import OdooLimits
from adapters.odoo.xmlrpc import UidCache, XmlRpcOdooClient
from domain.instance import ApiType, Instance
from domain.odoo import OdooClient, OdooClientFactory


class HttpOdooClientFactory:
    def __init__(self, http: httpx.AsyncClient, uids: UidCache, limits: OdooLimits):
        self._http = http
        self._uids = uids
        self._limits = limits

    def for_instance(self, instance: Instance) -> OdooClient:
        if instance.api_type == ApiType.JSON_2:
            return Json2OdooClient(instance, self._http, self._limits)
        return XmlRpcOdooClient(instance, self._http, self._uids, self._limits)


def get_odoo_client_factory(request: Request) -> OdooClientFactory:
    state = request.app.state
    return HttpOdooClientFactory(
        state.odoo_http, state.odoo_uid_cache, state.odoo_limits
    )
