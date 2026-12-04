"""Client IP handling shared by the API and crowd upload routes."""
from __future__ import annotations

import ipaddress


def client_ip(request) -> str:
    """Return the real client IP without trusting spoofable headers.

    In production uvicorn binds 127.0.0.1 and only cloudflared (running on the
    same host) can reach it, so `cf-connecting-ip` is trusted ONLY when the TCP
    peer is loopback. A request that reaches the port directly from another
    machine is identified by its socket address; any header it sends is ignored.
    `X-Forwarded-For` is never trusted. Run uvicorn with --no-proxy-headers
    (see deploy/foreverticker-web.service) so the peer stays 127.0.0.1.
    """
    peer = request.client.host if request.client else ""
    try:
        is_local = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        is_local = False
    if is_local:
        cf = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf:
            return cf
    return peer or "unknown"
