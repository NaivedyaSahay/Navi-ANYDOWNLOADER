"""Strict URL validation and SSRF protection helpers."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlparse

MAX_URL_LENGTH = 2048

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}

BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
    ".arpa",
)

CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


class URLValidationError(ValueError):
    """Raised when a URL fails syntax, scheme, or SSRF safety checks."""


def _assert_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    """Ensure an IP address is globally routable and not private/reserved."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        _assert_public_ip(ip.ipv4_mapped)
        return

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
        or (isinstance(ip, ipaddress.IPv4Address) and ip in CGNAT_NETWORK)
    ):
        raise URLValidationError(
            "Access to local or private network addresses is not permitted."
        )


def sanitize_filename(name: str, fallback: str = "media") -> str:
    """Return a filesystem- and header-safe filename stem."""
    cleaned = re.sub(r'[\r\n\t/\\:*?"<>|\x00-\x1f]+', " ", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        return fallback
    return cleaned[:100].strip(" .") or fallback


def validate_public_url(raw_url: str) -> str:
    """Validate that a URL is HTTP/HTTPS and resolves exclusively to public IPs."""
    if not isinstance(raw_url, str):
        raise URLValidationError("Please provide a valid URL.")

    url = raw_url.strip()
    if not url:
        raise URLValidationError("Please enter a media URL.")
    if len(url) > MAX_URL_LENGTH:
        raise URLValidationError("URL exceeds maximum allowed length.")

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise URLValidationError("Only HTTP and HTTPS URLs are supported.")

    if parsed.username or parsed.password:
        raise URLValidationError("URLs containing embedded credentials are not supported.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise URLValidationError("URL must include a valid domain name.")

    if hostname in BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in BLOCKED_SUFFIXES):
        raise URLValidationError(
            "Access to local or private network addresses is not permitted."
        )

    port = parsed.port or (443 if scheme == "https" else 80)

    # Check if hostname is already an IP literal
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        _assert_public_ip(literal_ip)
        return url

    # Resolve DNS and verify every returned IP is public
    try:
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise URLValidationError(
            "Could not resolve the domain name. Please check the URL and try again."
        ) from exc

    resolved_ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for entry in addr_info:
        sockaddr = entry[4]
        if not sockaddr:
            continue
        ip_str = sockaddr[0].split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        _assert_public_ip(ip_obj)
        resolved_ips.append(ip_obj)

    if not resolved_ips:
        raise URLValidationError("Could not resolve a valid public address for this URL.")

    return url
