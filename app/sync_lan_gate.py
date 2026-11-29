"""Sync-only gate for the network listener (B4). Wraps the whole app: only the device API answers, everything else is 404.

The rest of the program (screens, login, admin pages) is never reachable through this listener. The allow list is exact
(method and path, no prefixes, no trailing slash, no HEAD or OPTIONS). Websockets are refused. Lifespan passes through.
"""
ALLOWED = frozenset({
    ("POST", "/sync/pairing/redeem"),
    ("POST", "/sync/pairing/status"),
    ("GET", "/sync/device/ping"),
    ("GET", "/sync/pull"),
    ("POST", "/sync/push"),
    ("POST", "/sync/rebaseline"),
})
_BODY = b'{"detail":"not found"}'


class SyncOnlyGate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind == "lifespan":
            await self.app(scope, receive, send)
            return
        if kind == "http" and (scope.get("method", ""), scope.get("path", "")) in ALLOWED:
            await self.app(scope, receive, send)
            return
        if kind == "http":
            await send({"type": "http.response.start", "status": 404, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(_BODY)).encode()),
                (b"cache-control", b"no-store")]})
            await send({"type": "http.response.body", "body": _BODY})
        elif kind == "websocket":
            await send({"type": "websocket.close", "code": 1008})
