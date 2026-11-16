import json

import httpx
import pytest

from adapters.odoo import HttpOdooClientFactory
from adapters.odoo.json2 import Json2OdooClient
from adapters.odoo.transport import OdooLimits
from adapters.odoo.xmlrpc import UidCache, XmlRpcOdooClient
from domain.errors import OdooAuthFailed, OdooCallError, OdooUnreachable
from domain.instance import ApiType, Instance
from domain.odoo import OdooModelInfo


def make_instance(**overrides) -> Instance:
    values = dict(
        id=1,
        name="i",
        odoo_db="db",
        url="https://odoo.test/",
        api_type=ApiType.JSON_2,
        api_key="key",
    )
    values.update(overrides)
    return Instance(**values)


LIMITS = OdooLimits(timeout_seconds=5, max_response_bytes=10_000)


def make_client(handler) -> tuple[Json2OdooClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Json2OdooClient(make_instance(), http, LIMITS), http


async def test_request_shape():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"id": 1, "name": "A"}])

    client, http = make_client(handler)
    result = await client.call(
        "res.partner", "read", [1], {"fields": ["name"]}, {"lang": "fr_FR"}
    )
    await http.aclose()
    request = seen[0]
    assert str(request.url) == "https://odoo.test/json/2/res.partner/read"
    assert request.headers["authorization"] == "bearer key"
    assert request.headers["x-odoo-database"] == "db"
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {
        "fields": ["name"],
        "ids": [1],
        "context": {"lang": "fr_FR"},
    }
    assert result == [{"id": 1, "name": "A"}]


async def test_ids_and_context_omitted():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=True)

    client, http = make_client(handler)
    await client.call("res.partner", "search", None, {"domain": []}, None)
    await http.aclose()
    assert bodies == [{"domain": []}]


async def test_list_models():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        assert request.url.path == "/json/2/ir.model/search_read"
        return httpx.Response(
            200, json=[{"id": 1, "model": "res.partner", "name": "Contact"}]
        )

    client, http = make_client(handler)
    models = await client.list_models()
    await http.aclose()
    assert bodies == [{"domain": [], "fields": ["model", "name"]}]
    assert models == [OdooModelInfo(model="res.partner", name="Contact")]


async def test_error_relayed_without_debug():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            422,
            json={
                "name": "odoo.exceptions.ValidationError",
                "message": "bad",
                "arguments": ["bad"],
                "context": {},
                "debug": "Traceback ...",
            },
        )

    client, http = make_client(handler)
    with pytest.raises(OdooCallError) as info:
        await client.call("res.partner", "create", None, {}, None)
    await http.aclose()
    exc = info.value
    assert exc.status == 422
    assert exc.name == "odoo.exceptions.ValidationError"
    assert exc.message == "bad"
    assert exc.arguments == ["bad"]
    assert "Traceback" not in str(vars(exc)) + str(exc)


async def test_401_is_auth_failed():
    client, http = make_client(lambda request: httpx.Response(401, json={}))
    with pytest.raises(OdooAuthFailed):
        await client.list_models()
    await http.aclose()


@pytest.mark.parametrize("status", [200, 502])
async def test_non_json_answers(status):
    client, http = make_client(
        lambda request: httpx.Response(
            status, text="<html>oops</html>", headers={"content-type": "text/html"}
        )
    )
    with pytest.raises(OdooUnreachable):
        await client.list_models()
    await http.aclose()


async def test_factory_picks_adapter():
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    factory = HttpOdooClientFactory(http, UidCache(), LIMITS)
    xmlrpc = factory.for_instance(
        make_instance(api_type=ApiType.XMLRPC, odoo_login="bot")
    )
    json2 = factory.for_instance(make_instance(api_type=ApiType.JSON_2))
    await http.aclose()
    assert isinstance(xmlrpc, XmlRpcOdooClient)
    assert isinstance(json2, Json2OdooClient)


@pytest.mark.parametrize("body", [{}, True, [1], [{"name": "x"}]])
async def test_list_models_malformed_answer(body):
    client, http = make_client(lambda request: httpx.Response(200, json=body))
    with pytest.raises(OdooUnreachable):
        await client.list_models()
    await http.aclose()


async def test_rejected_header_never_quotes_the_key():
    # h11 refuses a header value with trailing whitespace and quotes it whole.
    key = "SECRETKEY "

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.LocalProtocolError(
            f"Illegal header value {request.headers['authorization'].encode()!r}"
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = Json2OdooClient(make_instance(api_key=key), http, LIMITS)
    with pytest.raises(OdooUnreachable) as info:
        await client.list_models()
    await http.aclose()
    assert "SECRETKEY" not in info.value.message
    assert "SECRETKEY" not in repr(info.value) + str(info.value)


async def test_limits_reach_the_adapter():
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"[" * 20))
    )
    client = Json2OdooClient(
        make_instance(), http, OdooLimits(timeout_seconds=5, max_response_bytes=10)
    )
    with pytest.raises(OdooUnreachable, match="too large"):
        await client.list_models()
    await http.aclose()


async def test_factory_passes_limits():
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"[" * 20))
    )
    factory = HttpOdooClientFactory(
        http, UidCache(), OdooLimits(timeout_seconds=5, max_response_bytes=10)
    )
    for api_type in (ApiType.JSON_2, ApiType.XMLRPC):
        client = factory.for_instance(make_instance(api_type=api_type, odoo_login="bot"))
        with pytest.raises(OdooUnreachable, match="too large"):
            await client.list_models()
    await http.aclose()
