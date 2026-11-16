"""The shared HTTP client for every Odoo call: the SSRF boundary of the gateway.

Addresses are checked at connect time, on the IPs the connection really uses
(no check-then-resolve gap, so DNS rebinding cannot swap the target), and
redirects and proxy environment variables are disabled. Every call runs under
one overall deadline and a response-size cap (the host is user-controlled).
"""

import asyncio
import json
import socket
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Any

import httpcore
import httpx

from config.settings import Settings
from domain.errors import OdooError, OdooTimeout, OdooUnreachable
from domain.network import OutboundPolicy

Resolver = Callable[[str, int], Awaitable[list[str]]]  # host, port -> IP strings


async def _getaddrinfo(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    # De-duplicated, resolver order kept.
    return list(dict.fromkeys(info[4][0] for info in infos))


class GuardedConnectError(httpcore.ConnectError):
    """A refusal written by GuardedNetworkBackend itself. Its text names no
    secret, so it is the only transport text relayed to the caller."""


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
            raise GuardedConnectError(f"Cannot resolve host {host}")
        try:
            addresses = [ip_address(ip.split("%", 1)[0]) for ip in resolved]
        except ValueError:
            raise GuardedConnectError(f"Cannot resolve host {host}") from None
        # Every address must pass: one private record is enough to refuse.
        # The IP is not quoted so internal DNS cannot be probed via errors.
        if not all(self._policy.address_allowed(host, ip) for ip in addresses):
            raise GuardedConnectError(f"Address not allowed for host {host}")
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
        raise GuardedConnectError("Unix sockets are not allowed")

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


@dataclass(frozen=True)
class OdooLimits:
    """Bounds of one Odoo call: overall deadline (DNS, connect, send and read)
    and maximum size of the (decoded) response body."""

    timeout_seconds: float
    max_response_bytes: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "OdooLimits":
        return cls(settings.odoo_timeout_seconds, settings.odoo_max_response_bytes)


@dataclass(frozen=True)
class OdooResponse:
    """A fully read Odoo answer (within OdooLimits)."""

    status_code: int
    content: bytes

    def json(self) -> Any:
        return json.loads(self.content)


# httpx/httpcore exception texts may quote request data (h11 quotes a rejected
# header value, i.e. the bearer key): only these fixed texts are relayed.
# Ordered from the most specific class.
_REQUEST_ERROR_TEXTS: tuple[tuple[type[Exception], str], ...] = (
    (httpx.ConnectError, "Cannot reach Odoo: connection failed"),
    (httpx.ProtocolError, "Cannot reach Odoo: protocol error"),
    (httpx.NetworkError, "Cannot reach Odoo: connection lost"),
    (httpx.UnsupportedProtocol, "Cannot reach Odoo: unsupported URL"),
    (httpx.DecodingError, "Unexpected answer from Odoo (undecodable body)"),
)


def _causes(exc: BaseException) -> list[BaseException]:
    """`exc` and its chain (__cause__, else __context__), cycles stopped."""
    chain: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and all(current is not seen for seen in chain):
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _request_error_text(exc: httpx.RequestError) -> str:
    chain = _causes(exc)
    for cause in chain:
        if isinstance(cause, GuardedConnectError):
            return f"Cannot reach Odoo: {cause}"
    if any(isinstance(cause, ssl.SSLCertVerificationError) for cause in chain):
        return "Cannot reach Odoo: TLS verification failed"
    if any(isinstance(cause, ssl.SSLError) for cause in chain):
        return "Cannot reach Odoo: TLS handshake failed"
    for cls, text in _REQUEST_ERROR_TEXTS:
        if isinstance(exc, cls):
            return text
    return "Cannot reach Odoo: transport error"


async def _read(
    http: httpx.AsyncClient, url: str, max_bytes: int, kwargs: dict[str, Any]
) -> OdooResponse:
    async with http.stream("POST", url, **kwargs) as response:
        status = response.status_code
        if response.is_redirect or 300 <= status < 400:
            raise OdooUnreachable(
                f"Odoo answered with a redirect (HTTP {status}): check the instance URL"
            )
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > max_bytes:
            raise OdooUnreachable("Odoo answer too large")
        chunks: list[bytes] = []
        size = 0
        # Decoded bytes are counted: a compressed body is capped on what it costs.
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > max_bytes:
                raise OdooUnreachable("Odoo answer too large")
            chunks.append(chunk)
    return OdooResponse(status, b"".join(chunks))


async def odoo_post(
    http: httpx.AsyncClient, url: str, limits: OdooLimits, **kwargs: Any
) -> OdooResponse:
    """POST to Odoo and read the answer within `limits`.

    Every client-side failure becomes an OdooError with a fixed text: the
    original exception is not chained (`from None`), as its text may quote the
    request (credentials included).
    """
    try:
        async with asyncio.timeout(limits.timeout_seconds):
            return await _read(http, url, limits.max_response_bytes, kwargs)
    except OdooError:
        raise
    except (TimeoutError, httpx.TimeoutException):
        raise OdooTimeout() from None
    except httpx.RequestError as exc:
        text = _request_error_text(exc)
        raise OdooUnreachable(text) from None
    except httpx.InvalidURL:
        raise OdooUnreachable("Cannot reach Odoo: invalid URL") from None
    except UnicodeError:
        # idna.IDNAError (host) or UnicodeEncodeError (non-ASCII header value).
        raise OdooUnreachable(
            "Cannot reach Odoo: the URL or the credentials contain invalid characters"
        ) from None
