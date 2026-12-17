"""Session guard for the desktop build.

When ORBITAL runs as a desktop application the API listens on a random loopback port.
Any other program, or any web page open in a browser, could still send requests to
that port (for example ``POST /api/paper/reset``). This ASGI middleware closes that
hole. It is enabled only when a session token is given (``ORBITAL_SESSION_TOKEN``), so
development mode and the test suite behave exactly as before.

* The desktop window first opens ``/__orbital/session?t=<token>``. That route sets an
  ``HttpOnly; SameSite=Strict`` cookie and redirects to ``/``.
* Every other HTTP request and every WebSocket must carry that cookie. Browsers never
  attach a ``SameSite=Strict`` cookie to cross-site requests, and other programs never
  see the token, which exists only in the memory of the launcher process.
* The ``Host`` header must be a loopback name, which blocks DNS-rebinding attacks.
"""
from __future__ import annotations

import hmac
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

COOKIE = "orbital_session"
SESSION_PATH = "/__orbital/session"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def _headers(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def _host_ok(host: str) -> bool:
    name = host if host.endswith("]") else host.rsplit(":", 1)[0]
    return name.lower() in LOOPBACK_HOSTS


class SessionGuard:
    def __init__(self, app, token: str):
        if not token or len(token) < 16:
            raise ValueError("session token must be at least 16 characters")
        self.app, self.token = app, token

    def _valid(self, value: str | None) -> bool:
        return bool(value) and hmac.compare_digest(value.encode(), self.token.encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = _headers(scope)
        if not _host_ok(headers.get("host", "")):
            return await self._deny(scope, send, 421, "Invalid host")

        if scope["type"] == "http" and scope["path"] == SESSION_PATH:
            given = parse_qs(scope.get("query_string", b"").decode()).get("t", [""])[0]
            if not self._valid(given):
                return await self._deny(scope, send, 403, "Invalid session")
            cookie = f"{COOKIE}={self.token}; Path=/; HttpOnly; SameSite=Strict"
            await send({"type": "http.response.start", "status": 303, "headers": [
                (b"location", b"/"), (b"set-cookie", cookie.encode()), (b"cache-control", b"no-store"),
                (b"content-length", b"0")]})
            await send({"type": "http.response.body", "body": b""})
            return

        jar = SimpleCookie()
        try:
            jar.load(headers.get("cookie", ""))
        except Exception:  # malformed cookie header
            pass
        morsel = jar.get(COOKIE)
        if not self._valid(morsel.value if morsel else None):
            return await self._deny(scope, send, 403, "ORBITAL desktop session required")
        return await self.app(scope, receive, send)

    @staticmethod
    async def _deny(scope, send, status: int, message: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = ('{"detail": "%s"}' % message).encode()
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _origin_is_loopback(origin: str) -> bool:
    """``Origin`` is ``scheme://host[:port]`` (or ``null`` for opaque origins, which is not loopback)."""
    if "://" not in origin:
        return False
    return _host_ok(origin.split("://", 1)[1].split("/", 1)[0])


class LocalOriginGuard:
    """Browser-facing protection for the source/dev server (no session token).

    * ``Host`` must be a loopback name (or one listed in ``extra_hosts``): blocks DNS rebinding.
    * State-changing requests (POST/PUT/PATCH/DELETE) and WebSockets coming from a web page of
      another site are refused: their ``Origin`` is not loopback, or ``Sec-Fetch-Site`` says
      ``cross-site``. This stops a page open in the user's browser from silently stopping the
      engine, resuming paused trading or resetting the simulated account (CSRF / WS hijacking).
    * Programs on this computer that send neither header (curl, scripts) are not affected.
    """

    def __init__(self, app, extra_hosts: set[str] | None = None):
        self.app = app
        self.extra_hosts = {h.lower() for h in (extra_hosts or set())}

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = _headers(scope)
        host = headers.get("host", "")
        name = host if host.endswith("]") else host.rsplit(":", 1)[0]
        if not (_host_ok(host) or name.lower() in self.extra_hosts):
            return await SessionGuard._deny(scope, send, 421, "Invalid host")
        unsafe = scope["type"] == "websocket" or scope.get("method", "GET").upper() in UNSAFE_METHODS
        if unsafe:
            origin = headers.get("origin")
            if origin is not None and not _origin_is_loopback(origin):
                return await SessionGuard._deny(scope, send, 403, "Cross-site request refused")
            if headers.get("sec-fetch-site", "") == "cross-site":
                return await SessionGuard._deny(scope, send, 403, "Cross-site request refused")
        return await self.app(scope, receive, send)
