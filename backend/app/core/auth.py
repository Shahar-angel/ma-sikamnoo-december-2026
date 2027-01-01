"""Supabase JWT verification against the project's JWKS. Asymmetric algorithms only."""
import asyncio
import logging
import time
from dataclasses import dataclass, field
from uuid import UUID

import httpx
import jwt
from fastapi import Request

from app.core.errors import UNAUTHORIZED, AppError
from app.core.ratelimit import client_ip

log = logging.getLogger("app")
ALGS = ("ES256", "RS256")  # never HS256 or none: the public key must not be usable as an HMAC secret
JWKS_MIN_INTERVAL = 60.0
JWKS_MAX_AGE = 600.0  # keys are refreshed (and replaced, so revoked keys drop out) when older than this
JWKS_GRACE = 120.0  # if the refresh keeps failing, stale keys are trusted this much longer, then fail closed
MAX_TOKEN = 8192


@dataclass(frozen=True)
class AuthUser:
    id: UUID
    token: str = field(repr=False)
    email: str | None = field(default=None, repr=False)  # the sign-in address, from the verified token; never logged


class Jwks:
    def __init__(self, http: httpx.AsyncClient, url: str):
        self.http, self.url = http, url
        self.keys: dict[str, object] = {}
        self.attempted = self.fetched = -1e9
        self.lock = asyncio.Lock()

    async def _refresh(self) -> None:
        self.attempted = time.monotonic()
        try:
            r = await self.http.get(self.url)
            r.raise_for_status()
            raw = r.json()["keys"]
            keys = {}
            for k in raw:
                try:
                    if isinstance(k.get("kid"), str):
                        keys[k["kid"]] = jwt.PyJWK(k).key
                except (jwt.PyJWTError, AttributeError):
                    continue
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            log.warning("jwks refresh failed")
            raise AppError(502, "upstream_error", "שירות ההתחברות אינו זמין כרגע")
        self.keys, self.fetched = keys, time.monotonic()

    async def get(self, kid: str):
        def age():
            return time.monotonic() - self.fetched

        if kid not in self.keys or age() > JWKS_MAX_AGE:
            async with self.lock:
                if (kid not in self.keys or age() > JWKS_MAX_AGE) and time.monotonic() - self.attempted >= JWKS_MIN_INTERVAL:
                    try:
                        await self._refresh()
                    except AppError:
                        if age() > JWKS_MAX_AGE + JWKS_GRACE:
                            raise
        if age() > JWKS_MAX_AGE + JWKS_GRACE:  # also when the refresh was skipped by the interval
            raise AppError(502, "upstream_error", "שירות ההתחברות אינו זמין כרגע")
        return self.keys.get(kid)


async def current_user(request: Request) -> AuthUser:
    st = request.app.state
    internal = request.scope.get("agent_internal", False)  # set only by the in-process transport (services/agent/api.py): the turn itself was limited
    if not internal:
        st.limiter.hit("ip:" + client_ip(request))  # before any crypto or network work
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > MAX_TOKEN:
        raise UNAUTHORIZED
    try:
        header = jwt.get_unverified_header(token)
        alg, kid = header.get("alg"), header.get("kid")
        if alg not in ALGS or not isinstance(kid, str):
            raise UNAUTHORIZED
        key = await st.jwks.get(kid)
        if key is None:
            raise UNAUTHORIZED
        claims = jwt.decode(
            token, key, algorithms=[alg], audience="authenticated", issuer=st.settings.auth_url,
            options={"require": ["exp", "sub", "iss", "aud"]}, leeway=5,
        )
        if not isinstance(claims["sub"], str) or claims.get("role") != "authenticated" or claims.get("is_anonymous"):
            raise UNAUTHORIZED
        email = claims.get("email")
        user = AuthUser(UUID(claims["sub"]), token, email if isinstance(email, str) and len(email) <= 254 else None)
    except (jwt.PyJWTError, ValueError, TypeError):
        raise UNAUTHORIZED
    if not internal:
        st.user_limiter.hit(f"user:{user.id}")  # its own table: anonymous IP traffic cannot evict it
    return user
