"""The shared HTTP client for every Odoo call: the SSRF boundary of the gateway.

Addresses are checked at connect time, on the IPs the connection really uses
(no check-then-resolve gap, so DNS rebinding cannot swap the target), and
redirects and proxy environment variables are disabled.
"""

import asyncio
import socket
from ipaddress import ip_address
from collections.abc import Awaitable, Callable

import httpcore
import httpx

from config.settings import Settings
from domain.errors import OdooTimeout, OdooUnreachable
from domain.network import OutboundPolicy

Resolver = Callable[[str, int], Awaitable[list[str]]]  # host, port -> IP strings


async def _getaddrinfo(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    # De-duplicated, resolver order kept.
    return list(dict.fromkeys(info[4][0] for info in infos))


class GuardedNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(
        self,
        policy: OutboundPolicy,
        inner: httpcore.AsyncNetworkBackend | None = None,
        resolver: Resolver | None = None,
    ):
        self._policy = policy
        self._inner = inner or httpcore.AnyIOBackend()
        self._resolver = resolver or _getaddrinfo

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        try:
            resolved = await self._resolver(host, port)
        except socket.gaierror:
            resolved = []
        if not resolved:
            raise httpcore.ConnectError(f"Cannot resolve host {host}")
        try:
            addresses = [ip_address(ip.split("%", 1)[0]) for ip in resolved]
        except ValueError:
            raise httpcore.ConnectError(f"Cannot resolve host {host}") from None
        # Every address must pass: one private record is enough to refuse.
        # The IP is not quoted so internal DNS cannot be probed via errors.
        if not all(self._policy.address_allowed(host, ip) for ip in addresses):
            raise httpcore.ConnectError(f"Address not allowed for host {host}")
        # TLS still verifies the original host name: httpcore passes the origin
        # host as server_hostname to start_tls.
        return await self._inner.connect_tcp(
            resolved[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("Unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class OdooTransport(httpx.AsyncHTTPTransport):
    def __init__(
        self,
        policy: OutboundPolicy,
        backend: httpcore.AsyncNetworkBackend | None = None,
    ):
        super().__init__(trust_env=False)
        # httpx 0.28 has no `network_backend` parameter, so the pool it built is
        # replaced by one using the guarded backend (hence the httpx<0.29 pin).
        # httpx's client defaults (DEFAULT_LIMITS), not httpcore's.
        limits = httpx.Limits(
            max_connections=100, max_keepalive_connections=20, keepalive_expiry=5.0
        )
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=backend or GuardedNetworkBackend(policy),
        )


def make_odoo_http_client(settings: Settings, policy: OutboundPolicy) -> httpx.AsyncClient:
    # trust_env=False: HTTP(S)_PROXY must not route around the address check.
    return httpx.AsyncClient(
        transport=OdooTransport(policy),
        timeout=httpx.Timeout(settings.odoo_timeout_seconds),
        follow_redirects=False,
        trust_env=False,
    )


async def odoo_post(http: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """POST to Odoo, turning transport failures and redirects into OdooErrors."""
    try:
        response = await http.post(url, **kwargs)
    except httpx.TimeoutException as exc:
        raise OdooTimeout() from exc
    except httpx.TransportError as exc:
        raise OdooUnreachable(f"Cannot reach Odoo: {exc}") from exc
    if response.is_redirect or 300 <= response.status_code < 400:
        raise OdooUnreachable(
            f"Odoo answered with a redirect (HTTP {response.status_code}): "
            "check the instance URL"
        )
    return response
