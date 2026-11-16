from dataclasses import dataclass
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_address,
    ip_network,
)
from urllib.parse import urlsplit

import httpx

from domain.errors import InstanceUrlInvalid, InstanceUrlNotAllowed

IPAddress = IPv4Address | IPv6Address


def _unwrap(ip: IPAddress) -> IPAddress:
    """IPv4-mapped IPv6 addresses (::ffff:a.b.c.d) are judged as their IPv4 form."""
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


_NAT64 = IPv6Network("64:ff9b::/96")
_NAT64_LOCAL_USE = IPv6Network("64:ff9b:1::/48")
_SIIT = IPv6Network("::ffff:0:0:0/96")
_IPV4_COMPATIBLE = IPv6Network("::/96")
_SITE_LOCAL = IPv6Network("fec0::/10")


def _embedded_ipv4(ip: IPv6Address) -> IPv4Address | None:
    """The IPv4 address an IPv6 transition form carries, if it is one."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    low32 = IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in _NAT64 or ip in _SIIT:
        return low32
    if ip in _IPV4_COMPATIBLE and int(ip) > 1:  # "::" and "::1" stay refused
        return low32
    return None


def is_public(ip: IPAddress) -> bool:
    """Fail closed: anything that is not globally routable is refused.

    IPv6 forms embedding an IPv4 address are judged on that IPv4 address.
    """
    if isinstance(ip, IPv6Address):
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return is_public(embedded)
        if ip.teredo is not None or ip in _NAT64_LOCAL_USE or ip in _SITE_LOCAL:
            return False
    return ip.is_global and not ip.is_multicast


@dataclass(frozen=True)
class OutboundPolicy:
    """Which addresses the gateway may reach when calling an Odoo instance.

    Public addresses are always allowed. `hostnames` and `networks` (from
    APP_ODOO_ALLOWED_HOSTS) are explicit operator exceptions, e.g. a development
    Odoo on localhost or a private network.
    """

    hostnames: frozenset[str] = frozenset()  # lower-cased
    networks: tuple[IPv4Network | IPv6Network, ...] = ()

    @classmethod
    def parse(cls, raw: str) -> "OutboundPolicy":
        hostnames: set[str] = set()
        networks: list[IPv4Network | IPv6Network] = []
        for entry in (part.strip() for part in raw.split(",")):
            if not entry:
                continue
            try:
                networks.append(ip_network(entry, strict=False))
            except ValueError:
                hostnames.add(entry.lower())
        return cls(frozenset(hostnames), tuple(networks))

    def address_allowed(self, host: str, ip: IPAddress) -> bool:
        ip = _unwrap(ip)
        return (
            is_public(ip)
            or host.lower() in self.hostnames
            or any(ip in network for network in self.networks if ip.version == network.version)
        )

    def check_url(self, url: str) -> None:
        """Save-time check. DNS names are re-checked at connect time.

        The URL must also be one the Odoo HTTP client (httpx) can send: an
        unsendable URL saved here would only fail later, at every call.
        """
        try:
            parts = urlsplit(url)
            host = parts.hostname
            parts.port  # raises ValueError on a non-numeric or out-of-range port
            httpx.URL(url).host  # .host decodes IDNA: raises on an invalid label
        except (ValueError, httpx.InvalidURL):  # IDNAError is a UnicodeError
            raise InstanceUrlInvalid() from None
        if parts.scheme not in ("http", "https") or not host:
            raise InstanceUrlInvalid()
        lowered = host.lower()
        if lowered == "localhost" or lowered.endswith(".localhost"):
            ip: IPAddress | None = ip_address("127.0.0.1")
        else:
            try:
                ip = ip_address(host)
            except ValueError:
                ip = None  # a regular host name
        if ip is not None and not self.address_allowed(host, ip):
            raise InstanceUrlNotAllowed()
