"""Unit tests for rate-limit client IP extraction.

These do not import app.main and do not need a database. The key function
must work with or without uvicorn --proxy-headers.
"""
from starlette.requests import Request

from app.core.rate_limit import get_real_client_ip


def _request(headers: dict[str, str] | None = None, client: tuple[str, int] | None = ("127.0.0.1", 12345)) -> Request:
    encoded = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": encoded,
        "client": client,
        "server": ("test", 80),
    }
    return Request(scope)


def test_uses_first_x_forwarded_for_hop():
    request = _request(
        {"x-forwarded-for": "203.0.113.10, 10.0.0.1, 10.0.0.2"},
        client=("10.0.0.2", 443),
    )
    assert get_real_client_ip(request) == "203.0.113.10"


def test_xff_without_uvicorn_proxy_headers_still_works():
    """Raw header is read even when request.client is still the proxy IP."""
    request = _request(
        {"x-forwarded-for": "198.51.100.20"},
        client=("10.0.0.1", 443),
    )
    assert get_real_client_ip(request) == "198.51.100.20"


def test_strips_ipv4_port_and_ipv6_brackets():
    assert get_real_client_ip(_request({"x-forwarded-for": "203.0.113.9:54321"})) == "203.0.113.9"
    assert get_real_client_ip(_request({"x-forwarded-for": "[2001:db8::1]:443"})) == "2001:db8::1"


def test_falls_back_to_x_real_ip_then_client_host():
    assert get_real_client_ip(_request({"x-real-ip": "192.0.2.5"})) == "192.0.2.5"
    assert get_real_client_ip(_request(client=("192.0.2.8", 80))) == "192.0.2.8"
    assert get_real_client_ip(_request(headers={"x-forwarded-for": "  ,  "}, client=None)) == "unknown"
