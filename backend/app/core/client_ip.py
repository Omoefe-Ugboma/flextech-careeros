"""The visitor's network address, from the trusted proxy header only.

Behind Fly.io every connection comes from Fly's proxy, so the visitor's
address is known only from a header the proxy sets. ``CLIENT_IP_HEADER``
names it, and only headers in TRUSTED_HEADERS may be named: each holds
one address chosen by the proxy. X-Forwarded-For and similar lists hold
whatever a visitor sent and are never read; neither is
``request.client``, which uvicorn fills from X-Forwarded-For.

Fly's documentation does not say that a Fly-Client-IP sent by a visitor
is replaced. If it were passed on beside the proxy's own, the request
would carry two, and is refused here.
"""

import ipaddress

from fastapi import Request

from app.core.config import settings

# The longest textual IPv6 address, with an embedded IPv4 one.
_MAX_LENGTH = 45

# Addresses no public visitor can have: seeing one means the header did
# not come from the public proxy path, or something else is in front.
_NOT_PUBLIC = [
    ipaddress.ip_network(network)
    for network in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "224.0.0.0/3",
        "::/127",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
]


class AddressRefused(Exception):
    """The trusted header is missing, repeated or not one public address."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def visitor_address(request: Request) -> str | None:
    """The address in one standard spelling; None when no trusted header
    is configured. Raises AddressRefused rather than guess."""
    header = settings.CLIENT_IP_HEADER
    if not header:
        return None
    values = request.headers.getlist(header)
    if not values:
        raise AddressRefused("missing")
    if len(values) > 1:
        raise AddressRefused("repeated")
    raw = values[0].strip()
    if not raw or len(raw) > _MAX_LENGTH or "%" in raw:
        raise AddressRefused("malformed")
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        raise AddressRefused("malformed")
    mapped = getattr(address, "ipv4_mapped", None)
    address = mapped or address
    if any(address in network for network in _NOT_PUBLIC if network.version == address.version):
        raise AddressRefused("not_public")
    return str(address)


def network_of(address: str, ipv6_prefix: int = 64) -> str:
    """What a limit counts: an IPv4 address, or an IPv6 network, since
    one customer can use every address inside a /64."""
    parsed = ipaddress.ip_address(address)
    if parsed.version == 4:
        return address
    return str(ipaddress.ip_network((parsed, ipv6_prefix), strict=False))
