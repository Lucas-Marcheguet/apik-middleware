import asyncio
import ssl

import httpcore
import httpx
import pytest

from adapters.odoo.transport import (
    GuardedNetworkBackend,
    OdooLimits,
    OdooTransport,
    make_odoo_http_client,
    odoo_post,
)
from config.settings import Settings
from domain.errors import OdooTimeout, OdooUnreachable
from domain.network import OutboundPolicy

LIMITS = OdooLimits(timeout_seconds=5, max_response_bytes=1000)


class FakeInner(httpcore.AsyncNetworkBackend):
    def __init__(self):
        self.calls: list[tuple[str, int]] = []

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.calls.append((host, port))
        return object()

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise AssertionError("unexpected")

    async def sleep(self, seconds):
        pass


def resolver_returning(*ips):
    async def resolve(host, port):
        return list(ips)

    return resolve


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:9/", "http://2130706433/", "http://[::ffff:127.0.0.1]/"],
)
async def test_blocks_private_literals(url):
    async with make_odoo_http_client(Settings(), OutboundPolicy()) as client:
        with pytest.raises(httpx.ConnectError, match="not allowed"):
            await client.get(url)


async def test_rejects_mixed_resolution():
    inner = FakeInner()
    backend = GuardedNetworkBackend(
        OutboundPolicy(), inner, resolver_returning("93.184.216.34", "10.0.0.5")
    )
    with pytest.raises(httpcore.ConnectError):
        await backend.connect_tcp("odoo.example.com", 443)
    assert inner.calls == []


async def test_connects_to_checked_address():
    inner = FakeInner()
    backend = GuardedNetworkBackend(
        OutboundPolicy(), inner, resolver_returning("93.184.216.34")
    )
    await backend.connect_tcp("odoo.example.com", 443)
    assert inner.calls == [("93.184.216.34", 443)]


async def test_allowlisted_network_connects():
    inner = FakeInner()
    backend = GuardedNetworkBackend(OutboundPolicy.parse("127.0.0.0/8"), inner)
    await backend.connect_tcp("127.0.0.1", 8069)
    assert inner.calls == [("127.0.0.1", 8069)]


async def test_client_settings():
    async with make_odoo_http_client(Settings(), OutboundPolicy()) as client:
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(Settings().odoo_timeout_seconds)
        limits = httpx.Limits(
            max_connections=100, max_keepalive_connections=20, keepalive_expiry=5.0
        )
        pool = client._transport._pool
        assert pool._max_connections == limits.max_connections
        assert pool._max_keepalive_connections == limits.max_keepalive_connections
        assert pool._keepalive_expiry == limits.keepalive_expiry


async def test_rejects_nat64_resolution_of_private_target():
    inner = FakeInner()
    backend = GuardedNetworkBackend(
        OutboundPolicy(), inner, resolver_returning("64:ff9b::a9fe:a9fe")
    )
    with pytest.raises(httpcore.ConnectError, match="not allowed"):
        await backend.connect_tcp("odoo.example.com", 443)
    assert inner.calls == []


def mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def raising(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


def tls_failure(cause: ssl.SSLError):
    def handler(request: httpx.Request) -> httpx.Response:
        try:
            raise cause
        except ssl.SSLError as exc:
            raise httpx.ConnectError(f"{exc} SECRET") from exc

    return handler


@pytest.mark.parametrize(
    "handler, expected",
    [
        (
            raising(httpx.LocalProtocolError("Illegal header value b'bearer SECRET '")),
            "Cannot reach Odoo: protocol error",
        ),
        (raising(httpx.RemoteProtocolError("SECRET")), "Cannot reach Odoo: protocol error"),
        (raising(httpx.ConnectError("SECRET")), "Cannot reach Odoo: connection failed"),
        (raising(httpx.ReadError("SECRET")), "Cannot reach Odoo: connection lost"),
        (raising(httpx.UnsupportedProtocol("SECRET")), "Cannot reach Odoo: unsupported URL"),
        (raising(httpx.DecodingError("SECRET")), "Unexpected answer from Odoo (undecodable body)"),
        (raising(httpx.InvalidURL("SECRET")), "Cannot reach Odoo: invalid URL"),
        (
            raising(UnicodeEncodeError("ascii", "SECRET\xe9", 6, 7, "SECRET")),
            "Cannot reach Odoo: the URL or the credentials contain invalid characters",
        ),
        (
            tls_failure(ssl.SSLCertVerificationError("SECRET")),
            "Cannot reach Odoo: TLS verification failed",
        ),
        (tls_failure(ssl.SSLError("SECRET")), "Cannot reach Odoo: TLS handshake failed"),
    ],
)
async def test_client_errors_get_a_fixed_text(handler, expected):
    # httpx/httpcore texts may quote request data (an h11 header error quotes the
    # Authorization value): only a fixed text per class may reach the message.
    async with mock_client(handler) as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(http, "https://odoo.test/x", LIMITS)
    assert info.value.message == expected
    assert "SECRET" not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


async def test_httpx_timeout_is_odoo_timeout():
    async with mock_client(raising(httpx.ReadTimeout("SECRET"))) as http:
        with pytest.raises(OdooTimeout) as info:
            await odoo_post(http, "https://odoo.test/x", LIMITS)
    assert "SECRET" not in str(info.value)


async def test_blocked_address_keeps_its_reason():
    async with make_odoo_http_client(Settings(), OutboundPolicy()) as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(http, "http://127.0.0.1:9/", LIMITS)
    assert info.value.message == "Cannot reach Odoo: Address not allowed for host 127.0.0.1"


async def test_unresolvable_host_keeps_its_reason():
    async with offline_client() as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(http, "https://odoo.example.com/", LIMITS)
    assert info.value.message == "Cannot reach Odoo: Cannot resolve host odoo.example.com"


async def test_invalid_port_is_unreachable():
    async with mock_client(lambda r: httpx.Response(200)) as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(http, "https://odoo.example.com:8o69/x", LIMITS)
    assert info.value.message == "Cannot reach Odoo: invalid URL"


def offline_client() -> httpx.AsyncClient:
    """The real transport, with a resolver that never answers: no network."""
    backend = GuardedNetworkBackend(OutboundPolicy(), FakeInner(), resolver_returning())
    transport = OdooTransport(OutboundPolicy(), backend)
    return httpx.AsyncClient(transport=transport, trust_env=False)


async def test_invalid_idna_host_is_unreachable():
    # idna.IDNAError (a UnicodeError) is raised by the request, not by httpx.URL.
    async with offline_client() as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(http, "https://xn--a.com/", LIMITS)
    assert "invalid characters" in info.value.message


async def test_non_ascii_header_is_unreachable():
    async with mock_client(lambda r: httpx.Response(200)) as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(
                http, "https://odoo.test/x", LIMITS, headers={"X-Odoo-Database": "d\xe9"}
            )
    assert "invalid characters" in info.value.message


async def test_response_is_read():
    async with mock_client(lambda r: httpx.Response(201, content=b"hello")) as http:
        response = await odoo_post(http, "https://odoo.test/x", LIMITS)
    assert (response.status_code, response.content) == (201, b"hello")


async def test_redirect_refused():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://x/"})

    async with mock_client(handler) as http:
        with pytest.raises(OdooUnreachable, match="redirect"):
            await odoo_post(http, "https://odoo.test/x", LIMITS)


async def test_oversized_body_refused():
    async with mock_client(lambda r: httpx.Response(200, content=b"x" * 1001)) as http:
        with pytest.raises(OdooUnreachable) as info:
            await odoo_post(http, "https://odoo.test/x", LIMITS)
    assert info.value.message == "Odoo answer too large"


async def test_oversized_stream_without_length_refused():
    chunks_sent = 0

    async def body():
        nonlocal chunks_sent
        for _ in range(100):
            chunks_sent += 1
            yield b"x" * 400

    async with mock_client(lambda r: httpx.Response(200, content=body())) as http:
        with pytest.raises(OdooUnreachable, match="too large"):
            await odoo_post(http, "https://odoo.test/x", LIMITS)
    assert chunks_sent < 100  # aborted, not read to the end


async def test_body_at_the_limit_accepted():
    async with mock_client(lambda r: httpx.Response(200, content=b"x" * 1000)) as http:
        response = await odoo_post(http, "https://odoo.test/x", LIMITS)
    assert len(response.content) == 1000


async def test_overall_deadline():
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    async with mock_client(slow) as http:
        with pytest.raises(OdooTimeout):
            await odoo_post(
                http, "https://odoo.test/x", OdooLimits(0.05, max_response_bytes=1000)
            )


async def test_slow_drip_body_hits_the_deadline():
    async def drip():
        for _ in range(100):
            await asyncio.sleep(0.02)
            yield b"x"

    async with mock_client(lambda r: httpx.Response(200, content=drip())) as http:
        with pytest.raises(OdooTimeout):
            await odoo_post(
                http, "https://odoo.test/x", OdooLimits(0.1, max_response_bytes=1000)
            )


def test_limits_from_settings():
    settings = Settings(odoo_timeout_seconds=7, odoo_max_response_bytes=123)
    assert OdooLimits.from_settings(settings) == OdooLimits(7, 123)
    assert Settings().odoo_max_response_bytes == 50 * 1024 * 1024
