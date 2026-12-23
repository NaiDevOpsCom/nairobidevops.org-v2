"""``safe_fetch``: the one way to fetch a URL we did not choose.

A job's apply link, and anything else that arrives from a feed or a form, is
attacker-controlled. Fetching it from the server is a server-side request forgery
risk: the URL can point at the loopback interface, the hosting network or a cloud
metadata service. Checking the hostname once is not enough, because DNS can give a
public address to the check and a private one to the connection (rebinding).

For every hop ``safe_fetch``:

1. allows only ``http`` on port 80 and ``https`` on port 443, with no credentials
   in the URL;
2. resolves the hostname **once** and refuses unless **every** address returned is
   a global unicast address;
3. connects to that exact address, sending the original hostname as the ``Host``
   header and the TLS server name, so a second DNS answer is never used;
4. follows a redirect itself, at most ``MAX_REDIRECTS`` times, repeating 1 to 3;
5. applies a connect and read timeout, a total deadline and a response size cap,
   and sends no cookies, no credentials and a fixed user agent.

The resolver and the transport are parameters, so tests never touch the network.

Rule: nothing outside this module may fetch an untrusted URL. ``/job/out/<id>`` only
redirects and never fetches, so it does not come here.

System Design v2.1 section 8 (SSRF and redirects), Task Plan v3.1 L4a.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import SplitResult, urljoin, urlsplit

USER_AGENT = "NDCJobsBot/1.0 (+https://nairobidevops.org/jobs)"
REQUEST_HEADERS: Mapping[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": "*/*",
    "Accept-Encoding": "identity",  # the size cap must apply to what is stored
    "Connection": "close",
}

DEFAULT_PORTS: Mapping[str, int] = {"http": 80, "https": 443}
MAX_REDIRECTS = 3
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
ALLOWED_METHODS = frozenset({"GET", "HEAD"})

TIMEOUT_SECONDS = 5.0  # each connect and each read
DEADLINE_SECONDS = 15.0  # the whole fetch, redirects included
MAX_BYTES = 1024 * 1024
MAX_URL_LENGTH = 2000
_CHUNK = 64 * 1024

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# Ranges that ``is_global`` accepts but that reach an IPv4 address through a
# translator, so the IPv4 target is hidden from the check.
_TRANSLATED_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64 well-known prefix
    ipaddress.ip_network("64:ff9b:1::/48"),  # NAT64 local-use prefix
)
# Cloud metadata endpoints. All are already non-global; listed so the reason is
# explicit and a future change to ``is_global`` cannot open them.
_METADATA_ADDRESSES = frozenset(
    ipaddress.ip_address(address)
    for address in ("169.254.169.254", "169.254.170.2", "100.100.100.200", "fd00:ec2::254")
)


class FetchError(Exception):
    """Base class: the fetch did not produce a response we may use."""


class UnsafeURLError(FetchError):
    """The URL, or an address it resolves to, is not allowed."""


class TooManyRedirectsError(FetchError):
    """More than ``MAX_REDIRECTS`` redirects."""


class ResponseTooLargeError(FetchError):
    """The body is larger than the size cap."""


class FetchTimeoutError(FetchError):
    """A connect or read timed out, or the total deadline passed."""


class FetchFailedError(FetchError):
    """A network, TLS or protocol error."""


@dataclass(frozen=True)
class Target:
    """One validated hop: where to connect and what to ask for."""

    scheme: str
    host: str  # the original hostname: Host header and TLS server name
    ip: str  # the single address we resolved and checked; the connection goes here
    port: int
    path: str  # path and query, never a fragment

    @property
    def url(self) -> str:
        return f"{self.scheme}://{self.host}{self.path}"


@dataclass(frozen=True)
class RawResponse:
    """What a transport returns for one hop."""

    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes


@dataclass(frozen=True)
class FetchResult:
    """The final response. ``url`` is where it came from after any redirects."""

    url: str
    status: int
    headers: Mapping[str, str]
    body: bytes
    redirects: int


Resolver = Callable[[str, int], list[str]]


class Transport(Protocol):
    """Performs one request to ``target.ip``. Must not resolve names or follow redirects."""

    def request(
        self, method: str, target: Target, *, timeout: float, deadline: float, max_bytes: int
    ) -> RawResponse: ...


# --- validation --------------------------------------------------------------------


def system_resolver(host: str, port: int) -> list[str]:
    """Resolve ``host`` with the system resolver. Returns every address, as text."""
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise FetchFailedError(f"could not resolve the host: {exc}") from exc
    return [str(result[4][0]) for result in results]


def check_address(address: str) -> IPAddress:
    """Return the parsed address, or raise ``UnsafeURLError`` if it is not global.

    Refuses loopback, private, link-local, multicast, reserved, unspecified, shared
    and documentation ranges (everything ``is_global`` rejects), IPv4-mapped IPv6,
    6to4 and Teredo (which embed an IPv4 address), NAT64 and cloud metadata addresses.
    """
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])  # drop an IPv6 zone id
    except ValueError as exc:
        raise UnsafeURLError("the host did not resolve to an IP address") from exc
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            raise UnsafeURLError("IPv4-mapped IPv6 addresses are not allowed")
        if ip.sixtofour is not None or ip.teredo is not None:
            raise UnsafeURLError("tunnelled IPv6 addresses are not allowed")
        if any(ip in network for network in _TRANSLATED_NETWORKS):
            raise UnsafeURLError("NAT64 addresses are not allowed")
    if ip in _METADATA_ADDRESSES:
        raise UnsafeURLError("cloud metadata addresses are not allowed")
    if not ip.is_global or ip.is_multicast:
        raise UnsafeURLError("the host resolves to a non-public address")
    return ip


def _split(url: str) -> SplitResult:
    if len(url) > MAX_URL_LENGTH:
        raise UnsafeURLError("the URL is too long")
    if any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise UnsafeURLError("the URL contains whitespace or control characters")
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - parsing the port raises ValueError when it is malformed
    except ValueError as exc:
        raise UnsafeURLError("the URL is malformed") from exc
    return parts


def validate(url: str, resolver: Resolver = system_resolver) -> Target:
    """Check one URL and resolve it to the single address to connect to.

    The hostname is resolved here and nowhere else. Every address in the answer must
    pass ``check_address``: an attacker who controls the DNS answer could otherwise
    list one public and one private address and hope the private one is used.
    """
    parts = _split(url)
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise UnsafeURLError("only http and https URLs are allowed")
    if parts.username is not None or parts.password is not None:
        raise UnsafeURLError("URLs with credentials are not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UnsafeURLError("the URL has no host")
    try:
        host = host.encode("idna").decode("ascii")  # what goes in the Host header
    except UnicodeError as exc:
        raise UnsafeURLError("the host name is not valid") from exc
    port = DEFAULT_PORTS[scheme] if parts.port is None else parts.port
    if port != DEFAULT_PORTS[scheme]:
        raise UnsafeURLError("only port 80 for http and port 443 for https are allowed")

    addresses = resolver(host, port)
    if not addresses:
        raise UnsafeURLError("the host did not resolve to any address")
    checked = [check_address(address) for address in addresses]

    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    netloc = f"[{host}]" if ":" in host else host
    return Target(scheme=scheme, host=netloc, ip=str(checked[0]), port=port, path=path)


# --- transport ---------------------------------------------------------------------


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to ``pinned_ip`` whatever ``host`` would resolve to now."""

    def __init__(self, host: str, pinned_ip: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """As above, with the certificate verified against the original hostname."""

    def __init__(self, host: str, pinned_ip: str, port: int, timeout: float) -> None:
        self._tls = ssl.create_default_context()  # verifies the chain and the hostname
        super().__init__(host, port, timeout=timeout, context=self._tls)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        raw = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


class PinnedTransport:
    """The real transport: standard library ``http.client`` over a pinned address."""

    def request(
        self, method: str, target: Target, *, timeout: float, deadline: float, max_bytes: int
    ) -> RawResponse:
        host = target.host.strip("[]")
        connection: http.client.HTTPConnection
        if target.scheme == "https":
            connection = _PinnedHTTPSConnection(host, target.ip, target.port, timeout)
        else:
            connection = _PinnedHTTPConnection(host, target.ip, target.port, timeout)
        try:
            connection.request(method, target.path, headers=dict(REQUEST_HEADERS))
            response = connection.getresponse()
            body = b"" if method == "HEAD" else _read_capped(response, deadline, max_bytes)
            headers = {name.lower(): value for name, value in response.getheaders()}
            return RawResponse(response.status, headers, body)
        except TimeoutError as exc:
            raise FetchTimeoutError("the server did not answer in time") from exc
        except (OSError, http.client.HTTPException) as exc:
            # ssl.SSLError (including a certificate that does not match) is an OSError.
            raise FetchFailedError(f"the request failed: {type(exc).__name__}") from exc
        finally:
            connection.close()


def _read_capped(response: http.client.HTTPResponse, deadline: float, max_bytes: int) -> bytes:
    declared = response.getheader("Content-Length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise ResponseTooLargeError(f"the response declares more than {max_bytes} bytes")
    chunks: list[bytes] = []
    total = 0
    while True:
        if time.monotonic() > deadline:
            raise FetchTimeoutError("the fetch passed its total deadline")
        chunk = response.read(_CHUNK)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > max_bytes:
            raise ResponseTooLargeError(f"the response is larger than {max_bytes} bytes")
        chunks.append(chunk)


# --- the helper ---------------------------------------------------------------------


def safe_fetch(
    url: str,
    *,
    method: str = "GET",
    max_bytes: int = MAX_BYTES,
    timeout: float = TIMEOUT_SECONDS,
    deadline_seconds: float = DEADLINE_SECONDS,
    resolver: Resolver = system_resolver,
    transport: Transport | None = None,
) -> FetchResult:
    """Fetch an untrusted URL. Raises a ``FetchError`` subclass if it cannot be done safely.

    A 4xx or 5xx answer is returned, not raised: the caller decides what a status
    means. ``method`` is ``GET`` or ``HEAD``. Redirects are followed here, never by
    the transport, and each one is validated like the first URL.
    """
    method = method.upper()
    if method not in ALLOWED_METHODS:
        raise ValueError(f"method must be GET or HEAD, got {method!r}")
    client = transport or PinnedTransport()
    deadline = time.monotonic() + deadline_seconds

    current = url
    for redirects in range(MAX_REDIRECTS + 1):
        if time.monotonic() > deadline:
            raise FetchTimeoutError("the fetch passed its total deadline")
        target = validate(current, resolver)
        response = client.request(
            method, target, timeout=timeout, deadline=deadline, max_bytes=max_bytes
        )
        if len(response.body) > max_bytes:  # a transport that ignored the cap
            raise ResponseTooLargeError(f"the response is larger than {max_bytes} bytes")
        location = response.headers.get("location", "").strip()
        if response.status not in REDIRECT_STATUSES or not location:
            return FetchResult(
                target.url, response.status, response.headers, response.body, redirects
            )
        current = urljoin(target.url, location)
    raise TooManyRedirectsError(f"more than {MAX_REDIRECTS} redirects")
