"""``safe_fetch``: SSRF defences. No test here resolves a real name or leaves the host."""

import http.server
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.common import netsafe
from apps.common.netsafe import (
    FetchFailedError,
    FetchTimeoutError,
    RawResponse,
    ResponseTooLargeError,
    Target,
    TooManyRedirectsError,
    UnsafeURLError,
    safe_fetch,
)

PUBLIC = "93.184.216.34"
PUBLIC_V6 = "2606:2800:220:1:248:1893:25c8:1946"


class FakeResolver:
    """Answers from a table and records every lookup."""

    def __init__(self, answers: dict[str, list[str] | list[list[str]]]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, host: str, port: int) -> list[str]:
        self.calls.append(host)
        answer = self.answers[host]
        if answer and isinstance(answer[0], list):  # a sequence: one answer per lookup
            nth = min(self.calls.count(host), len(answer)) - 1
            return list(answer[nth])
        return [str(item) for item in answer]


class FakeTransport:
    """Returns canned responses by URL and records where it was told to connect."""

    def __init__(self, responses: dict[str, RawResponse] | None = None) -> None:
        self.responses = responses or {}
        self.targets: list[Target] = []
        self.methods: list[str] = []

    def request(
        self, method: str, target: Target, *, timeout: float, deadline: float, max_bytes: int
    ) -> RawResponse:
        self.targets.append(target)
        self.methods.append(method)
        return self.responses.get(target.url, RawResponse(200, {}, b"ok"))


def redirect(location: str, status: int = 302) -> RawResponse:
    return RawResponse(status, {"location": location}, b"")


def fetch(
    url: str, resolver: FakeResolver, transport: FakeTransport | None = None
) -> FakeTransport:
    transport = transport or FakeTransport()
    safe_fetch(url, resolver=resolver, transport=transport)
    return transport


# --- a normal fetch -------------------------------------------------------------------


def test_public_url_is_fetched_from_the_resolved_address() -> None:
    resolver = FakeResolver({"jobs.example.org": [PUBLIC]})
    transport = FakeTransport({"https://jobs.example.org/a?b=1": RawResponse(200, {}, b"hello")})
    result = safe_fetch(
        "https://jobs.example.org/a?b=1#fragment", resolver=resolver, transport=transport
    )
    assert (result.status, result.body, result.redirects) == (200, b"hello", 0)
    assert result.url == "https://jobs.example.org/a?b=1"  # the fragment is never sent
    (target,) = transport.targets
    assert (target.host, target.ip, target.port) == ("jobs.example.org", PUBLIC, 443)
    assert resolver.calls == ["jobs.example.org"]


def test_error_statuses_are_returned_not_raised() -> None:
    resolver = FakeResolver({"example.org": [PUBLIC]})
    transport = FakeTransport({"http://example.org/gone": RawResponse(410, {}, b"")})
    assert (
        safe_fetch("http://example.org/gone", resolver=resolver, transport=transport).status == 410
    )


def test_head_is_allowed_and_other_methods_are_not() -> None:
    resolver = FakeResolver({"example.org": [PUBLIC]})
    transport = FakeTransport()
    safe_fetch("http://example.org/", method="head", resolver=resolver, transport=transport)
    assert transport.methods == ["HEAD"]
    with pytest.raises(ValueError, match="GET or HEAD"):
        safe_fetch("http://example.org/", method="POST", resolver=resolver, transport=transport)


def test_ipv6_public_address_is_allowed() -> None:
    resolver = FakeResolver({"example.org": [PUBLIC_V6]})
    assert fetch("https://example.org/", resolver).targets[0].ip == PUBLIC_V6


# --- scheme, port, credentials ----------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.org/file",
        "file:///etc/passwd",
        "gopher://example.org/",
        "javascript:alert(1)",
        "data:text/plain,hi",
        "//example.org/",
        "example.org/path",
        "",
    ],
)
def test_only_http_and_https_are_allowed(url: str) -> None:
    resolver = FakeResolver({"example.org": [PUBLIC]})
    with pytest.raises(UnsafeURLError):
        fetch(url, resolver)
    assert resolver.calls == []  # refused before any lookup


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org:8080/",
        "http://example.org:22/",
        "https://example.org:8443/",
        "http://example.org:443/",
        "https://example.org:80/",
        "http://example.org:0/",
        "http://example.org:99999/",
        "http://example.org:abc/",
    ],
)
def test_only_the_default_port_of_each_scheme_is_allowed(url: str) -> None:
    resolver = FakeResolver({"example.org": [PUBLIC]})
    with pytest.raises(UnsafeURLError):
        fetch(url, resolver)
    assert resolver.calls == []


def test_explicit_default_ports_are_allowed() -> None:
    resolver = FakeResolver({"example.org": [PUBLIC]})
    assert fetch("http://example.org:80/", resolver).targets[0].port == 80
    assert fetch("https://example.org:443/", resolver).targets[0].port == 443


@pytest.mark.parametrize(
    "url",
    [
        "http://user:pass@example.org/",
        "http://user@example.org/",
        "http://example.org@10.0.0.1/",  # the real host is 10.0.0.1
        "http://exa mple.org/",
        "http://example.org/\r\nX-Injected: 1",
        "http://example.org/" + "a" * 2100,
        "http:///no-host",
    ],
)
def test_credentials_and_malformed_urls_are_refused(url: str) -> None:
    resolver = FakeResolver({"example.org": [PUBLIC], "10.0.0.1": ["10.0.0.1"]})
    with pytest.raises(UnsafeURLError):
        fetch(url, resolver)


# --- non-public addresses ----------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",  # loopback
        "127.255.255.254",
        "10.0.0.5",  # private
        "172.16.0.1",
        "192.168.1.1",
        "169.254.1.1",  # link-local
        "169.254.169.254",  # cloud metadata
        "169.254.170.2",
        "100.100.100.200",
        "100.64.0.1",  # shared address space (carrier NAT)
        "0.0.0.0",  # noqa: S104 - an address under test, not a bind
        "224.0.0.1",  # multicast
        "240.0.0.1",  # reserved
        "255.255.255.255",
        "192.0.2.1",  # documentation
        "198.18.0.1",  # benchmarking
        "::1",  # IPv6 loopback
        "::",
        "fe80::1",  # IPv6 link-local
        "fe80::1%eth0",
        "fc00::1",  # unique local
        "fd00:ec2::254",  # IPv6 cloud metadata
        "ff02::1",  # IPv6 multicast
        "2001:db8::1",  # documentation
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
        "::ffff:10.0.0.1",
        "::ffff:8.8.8.8",  # IPv4-mapped, even of a public address
        "2002:7f00:1::",  # 6to4 wrapping 127.0.0.1
        "2001:0:4136:e378:8000:63bf:3fff:fdd2",  # Teredo
        "64:ff9b::7f00:1",  # NAT64 wrapping 127.0.0.1
        "64:ff9b:1::a00:1",
    ],
)
def test_non_global_addresses_are_refused(address: str) -> None:
    resolver = FakeResolver({"evil.example": [address]})
    transport = FakeTransport()
    with pytest.raises(UnsafeURLError):
        fetch("http://evil.example/", resolver, transport)
    assert transport.targets == []  # no connection was attempted
    with pytest.raises(UnsafeURLError):
        netsafe.check_address(address)


def test_one_private_address_among_public_ones_refuses_the_request() -> None:
    resolver = FakeResolver({"mixed.example": [PUBLIC, "10.0.0.5", PUBLIC_V6]})
    transport = FakeTransport()
    with pytest.raises(UnsafeURLError):
        fetch("https://mixed.example/", resolver, transport)
    assert transport.targets == []


def test_a_host_that_resolves_to_nothing_or_to_garbage_is_refused() -> None:
    with pytest.raises(UnsafeURLError):
        fetch("http://empty.example/", FakeResolver({"empty.example": []}))
    with pytest.raises(UnsafeURLError):
        fetch("http://odd.example/", FakeResolver({"odd.example": ["not-an-ip"]}))


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "2130706433",  # decimal for 127.0.0.1
        "017700000001",  # octal
        "0177.0.0.1",  # dotted octal
        "0x7f.0.0.1",  # dotted hex
        "0x7f000001",  # hex
        "127.1",  # short form
        "10.0.0.1",
        "3232235521",  # decimal for 192.168.0.1
        "0300.0250.0.1",  # octal for 192.168.0.1
        "[::1]",
        "[::ffff:127.0.0.1]",
        "[fe80::1]",
        "localhost",
    ],
)
def test_numeric_and_literal_forms_of_private_addresses_are_refused(host: str) -> None:
    """Uses the real system resolver: these forms resolve without any DNS query."""
    transport = FakeTransport()
    with pytest.raises(UnsafeURLError):
        safe_fetch(f"http://{host}/", transport=transport)
    assert transport.targets == []


# --- redirects ---------------------------------------------------------------------------


def test_redirects_are_followed_and_each_hop_is_resolved_and_checked() -> None:
    resolver = FakeResolver({"a.example": [PUBLIC], "b.example": [PUBLIC_V6]})
    transport = FakeTransport(
        {
            "http://a.example/start": redirect("https://b.example/next"),
            "https://b.example/next": redirect("/final", status=308),  # relative
            "https://b.example/final": RawResponse(200, {}, b"done"),
        }
    )
    result = safe_fetch("http://a.example/start", resolver=resolver, transport=transport)
    assert (result.url, result.body, result.redirects) == ("https://b.example/final", b"done", 2)
    assert resolver.calls == ["a.example", "b.example", "b.example"]
    assert [target.ip for target in transport.targets] == [PUBLIC, PUBLIC_V6, PUBLIC_V6]


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://internal.example/secret",  # resolves to a private address
        "http://[::1]/",
        "http://2130706433/",
        "//internal.example/secret",  # scheme-relative
        "ftp://a.example/file",
        "file:///etc/passwd",
        "http://a.example:8080/",
        "http://user:pass@a.example/",
    ],
)
def test_redirect_to_a_private_or_disallowed_target_is_refused(location: str) -> None:
    def resolve(host: str, port: int) -> list[str]:
        table = {"a.example": [PUBLIC], "internal.example": ["10.0.0.7"]}
        return table[host] if host in table else netsafe.system_resolver(host, port)

    transport = FakeTransport({"http://a.example/": redirect(location)})
    with pytest.raises(UnsafeURLError):
        safe_fetch("http://a.example/", resolver=resolve, transport=transport)
    assert [target.url for target in transport.targets] == ["http://a.example/"]  # first hop only


def test_at_most_three_redirects_are_followed() -> None:
    resolver = FakeResolver({"a.example": [PUBLIC]})
    hops = {f"http://a.example/{n}": redirect(f"/{n + 1}") for n in range(10)}

    three = FakeTransport({**hops, "http://a.example/3": RawResponse(200, {}, b"end")})
    assert safe_fetch("http://a.example/0", resolver=resolver, transport=three).redirects == 3

    endless = FakeTransport(hops)
    with pytest.raises(TooManyRedirectsError):
        safe_fetch("http://a.example/0", resolver=resolver, transport=endless)
    assert len(endless.targets) == 4  # the first request and three redirects, no more


def test_a_redirect_status_without_a_location_is_returned_as_is() -> None:
    resolver = FakeResolver({"a.example": [PUBLIC]})
    transport = FakeTransport({"http://a.example/": RawResponse(302, {}, b"")})
    result = safe_fetch("http://a.example/", resolver=resolver, transport=transport)
    assert (result.status, result.redirects) == (302, 0)


# --- DNS rebinding -----------------------------------------------------------------------


def test_rebinding_resolver_cannot_move_the_connection() -> None:
    """The name answers with a public address first and loopback on every later lookup.

    The check and the connection must use the same answer: one lookup, and the
    connection goes to the address that was checked.
    """
    resolver = FakeResolver({"rebind.example": [[PUBLIC], ["127.0.0.1"]]})
    transport = fetch("http://rebind.example/", resolver)
    assert resolver.calls == ["rebind.example"]  # resolved exactly once
    (target,) = transport.targets
    assert target.ip == PUBLIC  # pinned to the checked address
    assert target.host == "rebind.example"  # Host header and TLS name stay the hostname


def test_rebinding_on_a_later_hop_is_caught_by_the_check_on_that_hop() -> None:
    resolver = FakeResolver({"rebind.example": [[PUBLIC], ["127.0.0.1"]]})
    transport = FakeTransport({"http://rebind.example/": redirect("/again")})
    with pytest.raises(UnsafeURLError):
        safe_fetch("http://rebind.example/", resolver=resolver, transport=transport)
    assert [target.ip for target in transport.targets] == [PUBLIC]  # never connected to loopback


# --- limits ------------------------------------------------------------------------------


def test_a_body_over_the_cap_is_refused_even_from_a_careless_transport() -> None:
    resolver = FakeResolver({"a.example": [PUBLIC]})
    transport = FakeTransport({"http://a.example/": RawResponse(200, {}, b"x" * 101)})
    with pytest.raises(ResponseTooLargeError):
        safe_fetch("http://a.example/", max_bytes=100, resolver=resolver, transport=transport)


def test_the_total_deadline_stops_a_slow_redirect_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    readings = [0.0, 1.0]  # the start and the first hop; every later reading is late

    def clock() -> float:
        return readings.pop(0) if readings else 100.0

    monkeypatch.setattr(time, "monotonic", clock)
    resolver = FakeResolver({"a.example": [PUBLIC]})
    transport = FakeTransport({"http://a.example/": redirect("/slow")})
    with pytest.raises(FetchTimeoutError):
        safe_fetch("http://a.example/", resolver=resolver, transport=transport)
    assert len(transport.targets) == 1


def test_a_name_that_does_not_resolve_is_a_fetch_error() -> None:
    with pytest.raises(FetchFailedError):
        netsafe.system_resolver("no such host.invalid", 80)


# --- the real transport, against a server on loopback --------------------------------------
# validate() would refuse 127.0.0.1, so these build the Target by hand: they test the
# transport's pinning, headers and limits, not the address check.


class Handler(http.server.BaseHTTPRequestHandler):
    seen: list[dict[str, str]] = []

    def do_GET(self) -> None:
        Handler.seen.append({name.lower(): value for name, value in self.headers.items()})
        if self.path == "/big":
            body = b"x" * 5000
        elif self.path == "/slow":
            time.sleep(1.0)
            body = b"late"
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        else:
            body = b"hello from " + self.path.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "session=abc")
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def server_port() -> Iterator[int]:
    Handler.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def real_request(port: int, path: str, **overrides: float | int | str) -> RawResponse:
    # The hostname does not exist: only the pinned address can make this work.
    target = Target("http", "pinned.invalid", "127.0.0.1", port, path)
    options: dict[str, float | int] = {
        "timeout": 2.0,
        "deadline": time.monotonic() + 5,
        "max_bytes": 1000,
    }
    method = str(overrides.pop("method", "GET"))
    options.update({key: value for key, value in overrides.items() if not isinstance(value, str)})
    return netsafe.PinnedTransport().request(
        method,
        target,
        timeout=float(options["timeout"]),
        deadline=float(options["deadline"]),
        max_bytes=int(options["max_bytes"]),
    )


def test_real_transport_connects_to_the_pinned_address_with_the_original_host(
    server_port: int,
) -> None:
    response = real_request(server_port, "/page?x=1")
    assert (response.status, response.body) == (200, b"hello from /page?x=1")
    (headers,) = Handler.seen
    assert headers["host"] == f"pinned.invalid:{server_port}"  # the name, not the address
    assert headers["user-agent"] == netsafe.USER_AGENT
    assert "NDCJobsBot" in netsafe.USER_AGENT and "nairobidevops.org" in netsafe.USER_AGENT
    assert headers["accept-encoding"] == "identity"
    assert not {"cookie", "authorization", "proxy-authorization", "referer"} & set(headers)


def test_real_transport_sends_no_cookie_back_and_does_not_follow_redirects(
    server_port: int,
) -> None:
    real_request(server_port, "/first")  # the server sets a cookie
    redirected = real_request(server_port, "/redirect")
    assert redirected.status == 302  # returned to safe_fetch, which validates the next hop
    assert redirected.headers["location"] == "/elsewhere"
    assert [("cookie" in headers) for headers in Handler.seen] == [False, False]


def test_real_transport_enforces_the_size_cap(server_port: int) -> None:
    with pytest.raises(ResponseTooLargeError):
        real_request(server_port, "/big", max_bytes=1000)
    assert real_request(server_port, "/big", max_bytes=5000).body == b"x" * 5000


def test_real_transport_times_out(server_port: int) -> None:
    with pytest.raises(FetchTimeoutError):
        real_request(server_port, "/slow", timeout=0.2)


def test_real_transport_head_returns_no_body(server_port: int) -> None:
    response = real_request(server_port, "/page", method="HEAD")
    assert (response.status, response.body) == (200, b"")


def test_real_transport_reports_a_refused_connection() -> None:
    target = Target("http", "pinned.invalid", "127.0.0.1", 1, "/")
    with pytest.raises(FetchFailedError):
        netsafe.PinnedTransport().request(
            "GET", target, timeout=1.0, deadline=time.monotonic() + 2, max_bytes=10
        )


def test_tls_connection_checks_the_certificate_against_the_hostname() -> None:
    connection = netsafe._PinnedHTTPSConnection("jobs.example.org", PUBLIC, 443, 1.0)
    assert connection._tls.check_hostname is True
    assert connection._tls.verify_mode.name == "CERT_REQUIRED"
    assert connection.host == "jobs.example.org"  # the server name sent in the handshake


# --- nothing else fetches ------------------------------------------------------------------

NETWORK_CODE = re.compile(
    r"^\s*(?:import|from)\s+(urllib\.request|urllib3|http\.client|requests|httpx|aiohttp|socket)\b",
    re.MULTILINE,
)
# heartbeat.py pings a dead-man URL that comes from our own env file, never from a feed.
ALLOWED = {"apps/common/netsafe.py", "apps/common/heartbeat.py"}


def test_no_other_module_opens_network_connections() -> None:
    backend = Path(__file__).resolve().parent.parent
    offenders = sorted(
        str(path.relative_to(backend))
        for folder in ("apps", "config", "scripts")
        for path in (backend / folder).rglob("*.py")
        if NETWORK_CODE.search(path.read_text(encoding="utf-8"))
        and str(path.relative_to(backend)) not in ALLOWED
    )
    assert offenders == [], f"fetch untrusted URLs only through netsafe.safe_fetch: {offenders}"
