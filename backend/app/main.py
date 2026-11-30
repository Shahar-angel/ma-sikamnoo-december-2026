import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents import get_engine
from app.api import app_settings, appointments, ai, attachments, bindings, customers, events, notifications, portal, profile, reminders, work_orders
from app.core.auth import Jwks
from app.core.config import Settings
from app.core.errors import install_error_handlers
from app.core.middleware import Guard
from app.core.ratelimit import RateLimiter
from app.services.messaging import get_sender
from app.services.supabase import SupabaseFactory


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry full request URLs
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(settings.request_timeout, connect=5.0))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await http.aclose()

    app = FastAPI(title="ma-sikamnoo", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.engine = get_engine(settings.ai_engine)  # unknown engine: startup error
    get_sender(settings.messaging)  # same for the message sender: nothing but the simulation exists yet
    app.state.sb = SupabaseFactory(http, settings)
    app.state.jwks = Jwks(http, f"{settings.auth_url}/.well-known/jwks.json")
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.portal_limiter = RateLimiter(settings.portal_rate_limit_per_minute)  # per IP and per token hash
    install_error_handlers(app)
    app.add_middleware(Guard)  # inside CORS, so its 500s carry CORS headers
    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.allowed_origins), allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Portal-Token"], max_age=600,
    )

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    v1 = APIRouter(prefix="/api/v1", max_body_size=1_000_000)  # inside the guard, so 413s keep our shape; uploads override
    for r in (profile.router, customers.router, work_orders.router, events.router, attachments.build_router(settings.max_upload_bytes),
              bindings.router, appointments.router, reminders.router, portal.router, notifications.router, app_settings.router, ai.router):
        v1.include_router(r)
    app.include_router(v1)
    return app
