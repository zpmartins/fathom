"""Fathom's web server answers only the computer it runs on (ADR-0017).

Fathom is a local application: the web UI, its API and the MCP endpoint
(``/mcp``) are for a browser or a tool on the computer where Fathom itself
runs. Two checks run
before any route, on every HTTP and WebSocket request:

- **the caller** must be that computer (a loopback address: ``127.0.0.0/8``
  or ``::1``), so nothing on the network reaches Fathom, even with the token
  and even when it listens on another address by mistake;
- **the address asked for** (the ``Host`` header) must be ``localhost``,
  ``127.0.0.1`` or ``[::1]`` (any port), so a web page on another site
  cannot point a name of its own at 127.0.0.1 and read Fathom through the
  browser (DNS rebinding).

In the Docker image (``FATHOM_CONTAINER=1``) the caller is Docker's port
proxy, never 127.0.0.1, so only the second check runs there; ``compose.yaml``
publishes the port on the host's 127.0.0.1 only, which keeps the network out.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}
REFUSED = (
    b"Fathom answers only the computer it runs on: open it there, at "
    b"http://127.0.0.1 or http://localhost.\n"
)
CONTAINER_ENV = "FATHOM_CONTAINER"

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def in_container() -> bool:
    """True in the Docker image (its Dockerfile sets ``FATHOM_CONTAINER=1``)."""
    return os.environ.get(CONTAINER_ENV, "").strip() == "1"


def is_loopback(address: str | None) -> bool:
    """A loopback IP (``127.x.x.x``, ``::1``, or IPv4 mapped into IPv6)."""
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def host_name(header: str) -> str:
    """The name in a ``Host`` header, without the port and brackets, lower case."""
    header = header.strip().lower()
    if header.startswith("["):  # [::1]:8765
        end = header.find("]")
        return header[1:end] if end > 0 else ""
    if header.count(":") == 1:
        header = header.split(":", 1)[0]
    return header.rstrip(".")


def is_local_host(header: str | None) -> bool:
    return bool(header) and host_name(header or "") in LOCAL_NAMES


def listen_address_ok(host: str) -> bool:
    """May ``fathom serve`` listen on ``host``? Loopback only; in the Docker
    image also ``0.0.0.0`` (the port is published on the host's 127.0.0.1)."""
    name = host_name(host) if host.startswith("[") else host.strip().lower()
    if name in LOCAL_NAMES or is_loopback(name):
        return True
    return in_container() and name in ("0.0.0.0", "::")  # noqa: S104 (only inside the Docker image, published on 127.0.0.1)


class LocalOnly:
    """ASGI middleware: refuse any request not from the computer Fathom runs on."""

    def __init__(self, app: ASGIApp, check_client: bool | None = None) -> None:
        self.app = app
        self.check_client = (not in_container()) if check_client is None else check_client

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or self.allowed(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(REFUSED)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": REFUSED})

    def allowed(self, scope: Scope) -> bool:
        hosts = [v for k, v in scope.get("headers", []) if k == b"host"]
        if len(hosts) != 1:
            return False
        if not is_local_host(hosts[0].decode("latin-1")):
            return False
        if not self.check_client:
            return True
        client = scope.get("client")
        return bool(client) and is_loopback(client[0])
