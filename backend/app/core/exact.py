"""Routes that parse JSON exactly: numbers become Decimal (never float), NaN/Infinity and exponents are rejected."""
import json
from decimal import Decimal

from fastapi.routing import APIRoute
from starlette.requests import Request


def _bad(_=None):
    raise json.JSONDecodeError("bad number", "", 0)


def _float(s: str) -> Decimal:
    return _bad() if "e" in s.lower() else Decimal(s)


class ExactRequest(Request):
    async def json(self):
        if not hasattr(self, "_json"):
            self._json = json.loads(await self.body(), parse_float=_float, parse_constant=_bad)
        return self._json


class ExactRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def h(request: Request):
            return await handler(ExactRequest(request.scope, request.receive, request._send))

        return h
