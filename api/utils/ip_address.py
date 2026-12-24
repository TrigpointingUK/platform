"""
IP address utilities for handling IPv4 and IPv6 addresses.

This module provides functions to normalize and truncate IP addresses
to fit legacy database constraints while preserving as much information
as possible.
"""

import ipaddress
from typing import Optional

from starlette.requests import Request

CLOUDFLARE_CLIENT_IP_HEADER = "cf-connecting-ip"


def normalize_ip_for_storage(ip_str: str, max_length: int = 15) -> str:
    """
    Normalize an IP address for storage in legacy varchar(15) columns.

    Handles IPv4, IPv6, and IPv4-mapped IPv6 addresses. For IPv6 addresses
    that exceed max_length, attempts to extract the IPv4 portion if present,
    otherwise truncates with a marker.

    Args:
        ip_str: IP address string to normalize
        max_length: Maximum length for the returned string (default: 15)

    Returns:
        Normalized IP address string, truncated if necessary

    Examples:
        >>> normalize_ip_for_storage("192.168.1.1")
        '192.168.1.1'
        >>> normalize_ip_for_storage("::ffff:192.168.1.1")  # IPv4-mapped IPv6
        '192.168.1.1'
        >>> normalize_ip_for_storage("2001:0db8:85a3::8a2e:0370:7334")
        '2001:db8:85a3:'  # Truncated with marker
    """
    if not ip_str:
        return ""

    if ip_str == "unknown":
        return "unknown"[:max_length]

    try:
        # Parse the IP address
        ip = ipaddress.ip_address(ip_str)

        # If it's IPv4, return as-is (max 15 chars)
        if isinstance(ip, ipaddress.IPv4Address):
            return str(ip)

        # If it's IPv6
        if isinstance(ip, ipaddress.IPv6Address):
            # Check if it's an IPv4-mapped IPv6 address (::ffff:192.168.1.1)
            if ip.ipv4_mapped:
                # Extract and return the IPv4 portion
                return str(ip.ipv4_mapped)

            # For pure IPv6, try to compress and truncate intelligently
            compressed = ip.compressed  # Use compressed form (shortest representation)

            if len(compressed) <= max_length:
                return compressed

            # If still too long, truncate with colon to indicate truncation
            # This preserves the network portion which is usually most useful
            return compressed[: max_length - 1] + ":"

    except ValueError:
        # If parsing fails, just truncate the string
        pass

    # Fallback: truncate the original string
    if len(ip_str) <= max_length:
        return ip_str

    return ip_str[: max_length - 1] + "…"


def get_client_ip_normalized(ip_str: str) -> str:
    """
    Get normalized client IP for storage in varchar(15) columns.

    This is a convenience wrapper around normalize_ip_for_storage
    specifically for client IP addresses from requests.

    Args:
        ip_str: IP address, usually from get_client_ip()

    Returns:
        Normalized IP address suitable for varchar(15) storage

    Prefer get_client_ip_for_storage(request) when you have the request.
    """
    return normalize_ip_for_storage(ip_str, max_length=15)


def get_client_ip(request: Request) -> str:
    """
    Return the IP address of the client that made the request.

    Behind Cloudflare this is CF-Connecting-IP, which Cloudflare sets to the
    address that connected to it. The ALB accepts HTTPS only from
    Cloudflare's ranges, so clients cannot forge the header. Without it (for
    example in local development) the direct peer address is used.

    X-Forwarded-For and X-Real-IP are deliberately ignored: their leftmost
    values are client-supplied, so any limit keyed on them can be sidestepped
    by sending a fresh value with each request.

    Use this for every per-IP limit and every stored or logged client IP.
    Per-IP limits should count against rate_limit_ip_bucket() of the result.
    """
    cf_ip = request.headers.get(CLOUDFLARE_CLIENT_IP_HEADER, "").strip()
    if cf_ip:
        try:
            return str(ipaddress.ip_address(cf_ip))
        except ValueError:
            pass

    return request.client.host if request.client else "unknown"


IPV6_RATE_LIMIT_PREFIX = 64


def rate_limit_ip_bucket(ip_str: str) -> str:
    """
    Return the identifier a per-IP rate limit should count against.

    An IPv6 client is normally given a whole /64 (or more), so it can use a
    new address for every request. Counting per full address would give it a
    fresh quota each time, so IPv6 addresses are grouped by their /64. IPv4
    addresses, and IPv4 addresses mapped into IPv6, are used as they are.
    Anything that does not parse (such as "unknown") is returned unchanged.

    Examples:
        >>> rate_limit_ip_bucket("203.0.113.7")
        '203.0.113.7'
        >>> rate_limit_ip_bucket("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
        '2001:db8:1:2::/64'
    """
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return ip_str

    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        network = ipaddress.IPv6Network(f"{ip}/{IPV6_RATE_LIMIT_PREFIX}", strict=False)
        return str(network)

    return str(ip)


IPV6_RATE_LIMIT_WIDE_PREFIX = 48


def rate_limit_ip_wide_bucket(ip_str: str) -> Optional[str]:
    """
    Return the IPv6 /48 a client belongs to, or None for anything else.

    ISPs and tunnel brokers commonly route a /56 or /48 to one customer, which
    is 256 or 65,536 separate /64s. A limit that should also cap such a
    customer as a whole counts against this bucket alongside
    rate_limit_ip_bucket(). IPv4 addresses (mapped or not) and unparseable
    values have no wider bucket.

    Examples:
        >>> rate_limit_ip_wide_bucket("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
        '2001:db8:1::/48'
        >>> rate_limit_ip_wide_bucket("203.0.113.7") is None
        True
    """
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return None

    if not isinstance(ip, ipaddress.IPv6Address) or ip.ipv4_mapped:
        return None
    network = ipaddress.IPv6Network(f"{ip}/{IPV6_RATE_LIMIT_WIDE_PREFIX}", strict=False)
    return str(network)


def get_client_ip_for_storage(request: Request) -> str:
    """
    Return the client IP normalised for the legacy varchar(15) columns.

    Example:
        >>> tphoto.ip_addr = get_client_ip_for_storage(request)
    """
    return get_client_ip_normalized(get_client_ip(request))
