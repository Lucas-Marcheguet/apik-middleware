import httpcore
import httpx
import pytest

from adapters.odoo.transport import GuardedNetworkBackend, make_odoo_http_client
from config.settings import Settings
from domain.network import OutboundPolicy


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
