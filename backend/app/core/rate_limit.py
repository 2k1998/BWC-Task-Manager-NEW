"""Shared rate limiter.

Lives in its own module (rather than in app.main) so routers can import the
limiter for their @limiter.limit(...) decorators without a circular import
back into app.main.
"""
from fastapi import Request
from slowapi import Limiter


def _first_hop_ip(header_value: str | None) -> str | None:
    """Return the original client from a forwarded-for / real-ip header.

    X-Forwarded-For is a comma-separated chain: client, proxy1, proxy2.
    The first hop is the original caller; later hops are the proxy chain.
    """
    if not header_value:
        return None
    first_hop = header_value.split(",")[0].strip()
    if not first_hop:
        return None
    # "[2001:db8::1]:1234" or "[2001:db8::1]"
    if first_hop.startswith("[") and "]" in first_hop:
        return first_hop[1:first_hop.index("]")] or None
    # IPv4 with an optional port ("1.2.3.4:5678"). IPv6 has multiple colons.
    if first_hop.count(":") == 1:
        host, _port = first_hop.split(":", 1)
        return host.strip() or None
    return first_hop


def get_real_client_ip(request: Request) -> str:
    """Client IP for rate-limit bucketing, aware of Render's reverse proxy.

    In production the app sits behind Render's proxy, so request.client.host is
    the proxy's address and every caller would share a single bucket without
    reading forwarded headers.

    This function reads X-Forwarded-For / X-Real-IP from the raw request
    headers. That works whether or not uvicorn was started with
    --proxy-headers --forwarded-allow-ips="*". Those flags still matter for
    request.client, HTTPS scheme (X-Forwarded-Proto), and access logs — set
    them on the Render start command — but rate-limit bucketing does not
    depend on uvicorn parsing the headers first.

    X-Forwarded-For is client-supplied and spoofable when the app is exposed
    directly, so do not deploy this without the trusted proxy in front.
    """
    forwarded_for = _first_hop_ip(request.headers.get("x-forwarded-for"))
    if forwarded_for:
        return forwarded_for
    real_ip = _first_hop_ip(request.headers.get("x-real-ip"))
    if real_ip:
        return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


limiter = Limiter(key_func=get_real_client_ip)
