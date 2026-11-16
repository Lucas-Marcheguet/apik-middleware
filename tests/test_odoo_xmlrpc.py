import asyncio
from xmlrpc.client import Fault, dumps, loads

import httpx
import pytest

from adapters.odoo.transport import OdooLimits
from adapters.odoo.xmlrpc import UidCache, XmlRpcOdooClient, fault_to_error, split_args
from domain.errors import (
    InstanceMisconfigured,
    OdooAuthFailed,
    OdooCallError,
    OdooTimeout,
    OdooUnreachable,
)
from domain.instance import ApiType, Instance
from domain.odoo import OdooModelInfo


LIMITS = OdooLimits(timeout_seconds=5, max_response_bytes=10_000)


def make_instance(**overrides) -> Instance:
    values = dict(
        id=1,
        name="i",
        odoo_db="db",
        url="https://odoo.test/",
        api_type=ApiType.XMLRPC,
        api_key="key",
        odoo_login="bot",
    )
    values.update(overrides)
    return Instance(**values)


class FakeOdoo:
    """Records every XML-RPC request; `answers` maps a method to a callable."""

    def __init__(self, **answers):
        self.calls: list[tuple[str, str, tuple]] = []
        self.answers = {"authenticate": lambda params: 7, **answers}

    def count(self, method: str) -> int:
        return sum(1 for _, m, _ in self.calls if m == method)

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        params, method = loads(request.content)
        self.calls.append((request.url.path, method, params))
        await asyncio.sleep(0)
        try:
            result = self.answers[method](params)
        except Fault as fault:
            return httpx.Response(200, content=dumps(fault).encode())
        return httpx.Response(200, content=dumps((result,), methodresponse=True).encode())


def client_for(odoo, instance=None, uids=None) -> XmlRpcOdooClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(odoo))
    return XmlRpcOdooClient(
        instance or make_instance(), http, uids or UidCache(), LIMITS
    )


async def test_list_models():
    odoo = FakeOdoo(
        execute_kw=lambda p: [{"model": "res.partner", "name": "Contact"}]
    )
    models = await client_for(odoo).list_models()
    assert models == [OdooModelInfo("res.partner", "Contact")]
    assert odoo.calls[0] == ("/xmlrpc/2/common", "authenticate", ("db", "bot", "key", {}))
    assert odoo.calls[1] == (
        "/xmlrpc/2/object",
        "execute_kw",
        ("db", 7, "key", "ir.model", "search_read", [[]], {"fields": ["model", "name"]}),
    )


async def test_list_models_non_string_name():
    odoo = FakeOdoo(execute_kw=lambda p: [{"model": "x.y", "name": False}])
    assert await client_for(odoo).list_models() == [OdooModelInfo("x.y", "")]


@pytest.mark.parametrize("answer", [{}, True, [1], [{"name": "x"}]])
async def test_list_models_malformed_answer(answer):
    odoo = FakeOdoo(execute_kw=lambda p: answer)
    with pytest.raises(OdooUnreachable):
        await client_for(odoo).list_models()


async def test_call_arguments():
    odoo = FakeOdoo(execute_kw=lambda p: [{"id": 1}])
    client = client_for(odoo)
    result = await client.call(
        "res.partner", "read", [1, 2], {"fields": ["name"]}, {"lang": "fr_FR"}
    )
    assert result == [{"id": 1}]
    assert odoo.calls[-1][2] == (
        "db", 7, "key", "res.partner", "read", [[1, 2], ["name"]],
        {"context": {"lang": "fr_FR"}},
    )
    await client.call("res.partner", "read", None, {"fields": ["name"]}, None)
    assert odoo.calls[-1][2] == (
        "db", 7, "key", "res.partner", "read", [["name"]], {}
    )


async def test_uid_is_cached():
    odoo = FakeOdoo(execute_kw=lambda p: [])
    client = client_for(odoo)
    await client.list_models()
    await client.list_models()
    assert odoo.count("authenticate") == 1


async def test_concurrent_first_calls_authenticate_once():
    odoo = FakeOdoo(execute_kw=lambda p: [])
    client = client_for(odoo)
    await asyncio.gather(*(client.list_models() for _ in range(5)))
    assert odoo.count("authenticate") == 1


async def test_credential_change_reauthenticates():
    odoo = FakeOdoo(execute_kw=lambda p: [])
    uids = UidCache()
    await client_for(odoo, make_instance(), uids).list_models()
    await client_for(odoo, make_instance(api_key="other"), uids).list_models()
    assert odoo.count("authenticate") == 2


async def test_stale_uid_retried_once():
    attempts = []

    def execute_kw(params):
        attempts.append(1)
        if len(attempts) == 1:
            raise Fault(3, "Access Denied")
        return [{"model": "a.b", "name": "AB"}]

    odoo = FakeOdoo(execute_kw=execute_kw)
    assert await client_for(odoo).list_models() == [OdooModelInfo("a.b", "AB")]
    assert odoo.count("authenticate") == 2


async def test_revoked_key_fails_after_one_retry():
    def execute_kw(params):
        raise Fault(3, "Access Denied")

    odoo = FakeOdoo(execute_kw=execute_kw)
    with pytest.raises(OdooAuthFailed):
        await client_for(odoo).list_models()
    assert odoo.count("authenticate") == 2
    assert odoo.count("execute_kw") == 2


async def test_authenticate_false():
    odoo = FakeOdoo(authenticate=lambda p: False)
    with pytest.raises(OdooAuthFailed):
        await client_for(odoo).list_models()


async def test_missing_login():
    odoo = FakeOdoo()
    with pytest.raises(InstanceMisconfigured):
        await client_for(odoo, make_instance(odoo_login=None)).list_models()
    assert odoo.calls == []


@pytest.mark.parametrize(
    "handler, error, text",
    [
        (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), OdooTimeout, None),
        (
            lambda r: (_ for _ in ()).throw(httpx.ConnectError("boom")),
            OdooUnreachable,
            "connection failed",
        ),
        (lambda r: httpx.Response(302, headers={"location": "https://x/"}), OdooUnreachable, "redirect"),
        (lambda r: httpx.Response(500), OdooUnreachable, "HTTP 500"),
        (lambda r: httpx.Response(200, content=b"<html>nope"), OdooUnreachable, "not XML-RPC"),
    ],
)
async def test_transport_errors(handler, error, text):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = XmlRpcOdooClient(make_instance(), http, UidCache(), LIMITS)
    with pytest.raises(error) as info:
        await client.list_models()
    if text:
        assert text in info.value.message


async def test_unencodable_params():
    odoo = FakeOdoo(execute_kw=lambda p: [])
    with pytest.raises(OdooCallError) as info:
        await client_for(odoo).call("res.partner", "search", None, {"limit": 2**40}, None)
    assert info.value.status == 422


@pytest.mark.parametrize(
    "fault, status, name, message",
    [
        (
            Fault(4, "You are not allowed to access 'Contact' (res.partner) records."),
            403,
            "odoo.exceptions.AccessError",
            "You are not allowed to access 'Contact' (res.partner) records.",
        ),
        (Fault(2, "Record does not exist or has been deleted."), 422, "odoo.exceptions.UserError", None),
        (
            Fault(1, 'Traceback (most recent call last):\n  File "x", line 1\nodoo.exceptions.MissingError: Record does not exist\n'),
            404,
            "odoo.exceptions.MissingError",
            "Record does not exist",
        ),
        (
            Fault(1, "Traceback (most recent call last):\nValueError: Invalid field 'foo' on model 'res.partner'\n"),
            500,
            "ValueError",
            "Invalid field 'foo' on model 'res.partner'",
        ),
        (Fault(1, "boom"), 500, "Fault", "boom"),
    ],
)
def test_fault_to_error(fault, status, name, message):
    error = fault_to_error(fault)
    assert isinstance(error, OdooCallError)
    assert (error.status, error.name) == (status, name)
    assert "Traceback" not in error.message
    if message:
        assert error.message == message


def test_fault_access_denied():
    assert isinstance(fault_to_error(Fault(3, "Access Denied")), OdooAuthFailed)


async def test_cache_keys_hold_no_secret():
    odoo = FakeOdoo(execute_kw=lambda p: [])
    uids = UidCache()
    await client_for(odoo, make_instance(), uids).list_models()
    await client_for(odoo, make_instance(api_key="other"), uids).list_models()
    for key in [*uids._uids, *uids._locks]:
        assert "key" not in repr(key)
        assert "bot" not in repr(key)
        assert "other" not in repr(key)
    assert len(uids._uids) == 1
    assert len(uids._locks) == 1


def test_fault_message_keeps_every_line():
    error = fault_to_error(
        Fault(2, "Record does not exist or has been deleted.\n(Record: res.partner(9,), User: 2)")
    )
    assert error.status == 422
    assert error.message == (
        "Record does not exist or has been deleted. (Record: res.partner(9,), User: 2)"
    )


def test_fault_message_access_error_multiline():
    error = fault_to_error(
        Fault(
            4,
            "You are not allowed to modify 'Companies' (res.company) records.\n\n"
            "Contact your administrator to request access if necessary.",
        )
    )
    assert error.status == 403
    assert error.message.startswith("You are not allowed to modify")


def test_fault_message_truncated():
    assert len(fault_to_error(Fault(2, "x" * 5000)).message) == 1000


@pytest.mark.parametrize(
    "method, ids, params, expected",
    [
        ("write", [7], {"vals": {"name": "x"}, "context": None}, ([[7], {"name": "x"}], {"context": None})),
        ("create", None, {"vals_list": [{"name": "x"}]}, ([[{"name": "x"}]], {})),
        (
            "search_read",
            None,
            {"domain": [], "fields": ["name"], "limit": 5},
            ([[]], {"fields": ["name"], "limit": 5}),
        ),
        ("name_search", None, {"domain": [], "limit": 5}, ([], {"domain": [], "limit": 5})),
        ("action_confirm", [3], {"x": 1}, ([[3]], {"x": 1})),
    ],
)
def test_split_args(method, ids, params, expected):
    assert split_args(method, ids, params) == expected


async def test_call_sends_positional_vals():
    odoo = FakeOdoo(execute_kw=lambda p: True)
    await client_for(odoo).call(
        "res.company", "write", [1], {"vals": {"name": "x"}}, {"lang": "fr_FR"}
    )
    assert odoo.calls[-1][2][5:] == ([[1], {"name": "x"}], {"context": {"lang": "fr_FR"}})
