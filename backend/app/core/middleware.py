"""Pure ASGI guard, inside CORS. Starlette's own 500 path re-raises, and uvicorn then logs the traceback
with values. Here an unhandled error is logged by type and path only, answered with a generic 500, never re-raised."""
import logging

from app.core.errors import resp

log = logging.getLogger("app")


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        api = scope["path"].startswith("/api/v1/")  # authenticated or token data: never cacheable, never leaks a Referer
        started = swap = False

        async def out(m):
            nonlocal started, swap
            if m["type"] == "http.response.start":
                started = True
                if m["status"] == 413:  # the framework's body limit answers in plain text: use our error shape
                    swap = True
                    return await replace(413, "payload_too_large", "הבקשה גדולה מדי")
                if api:
                    m = {**m, "headers": [*m.get("headers", []), (b"cache-control", b"no-store"), (b"referrer-policy", b"no-referrer")]}
            elif swap:
                return
            await send(m)

        async def replace(status, code, msg):
            r = resp(status, code, msg)
            await send({"type": "http.response.start", "status": status, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(r.body)).encode()),
                (b"cache-control", b"no-store"), (b"referrer-policy", b"no-referrer")]})
            await send({"type": "http.response.body", "body": r.body})

        try:
            await self.app(scope, receive, out)
        except Exception as e:
            log.error("unhandled %s on %s %s", type(e).__name__, scope["method"], scope["path"])  # no text, no traceback
            try:
                if started:
                    await send({"type": "http.response.body", "body": b"", "more_body": False})  # close what was begun
                else:
                    started = True
                    await replace(500, "internal_error", "אירעה שגיאה. נסו שוב מאוחר יותר")
            except Exception:
                pass
