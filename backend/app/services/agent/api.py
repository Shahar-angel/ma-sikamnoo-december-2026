"""The app's own routes, called in-process with the professional's own token: the agent has no second way to write. Same validation, RLS and audit
as the screens."""
import json
from decimal import Decimal

import httpx
from fastapi import Request

from app.core.errors import AppError
from app.core.ratelimit import client_ip


class Api:
    def __init__(self, request: Request):
        self._base = f"http://{request.headers.get('host') or 'localhost'}/api/v1"  # the host the caller used: it already passed the host check
        ip = client_ip(request)  # the caller's own address: the in-process calls count against them, not against everyone
        self._head = {"Authorization": request.headers.get("authorization", ""), "X-Forwarded-For": ip}
        app = request.app

        async def inside(scope, receive, send):
            await app({**scope, "agent_internal": True}, receive, send)

        self._transport = httpx.ASGITransport(app=inside, client=(ip, 0))

    async def call(self, method: str, path: str, body: dict | None = None) -> dict:
        content = None if body is None else json.dumps(body, default=lambda v: float(v) if isinstance(v, Decimal) else str(v))
        async with httpx.AsyncClient(transport=self._transport, base_url=self._base, timeout=20) as c:
            r = await c.request(method, path, content=content, headers={**self._head, **({"Content-Type": "application/json"} if content else {})})
        if r.is_success:
            return r.json() if r.content else {}
        err = (r.json() or {}).get("error", {}) if r.headers.get("content-type", "").startswith("application/json") else {}
        raise AppError(r.status_code, err.get("code", "failed"), err.get("message", "הפעולה נכשלה"))

    async def get(self, path: str) -> dict:
        return await self.call("GET", path)

    async def maybe(self, path: str) -> dict | None:
        """GET, with "not found" as None."""
        try:
            return await self.get(path)
        except AppError as e:
            if e.status in (404, 422):
                return None
            raise
