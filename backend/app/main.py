import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents import get_engine
from app.agents.agent_model import AgentModel
from app.api import agent as agent_api, app_settings, appointments, ai, calendar as calendar_api, attachments, bindings, customers, events, live as live_api, news, notifications, portal, profile, push as push_api, reminders, terms, unsubscribe, work_orders
from app.core.auth import Jwks
from app.core.config import Settings
from app.core.errors import install_error_handlers
from app.core.middleware import Guard
from app.core.ratelimit import RateLimiter
from app.services.calendar_sync import Calendar
from app.services.google_calendar import Google, Vault
from app.services.messaging import get_sender
from app.services import stt
from app.services.live import Live
from app.services.push import Push
from app.services.stt import Stt
from app.services.supabase import SupabaseFactory


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None,
               google_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry full request URLs
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(settings.request_timeout, connect=5.0))

    ghttp = httpx.AsyncClient(transport=google_transport, trust_env=False)  # its own client: Google never sees a Supabase header

    phttp = httpx.AsyncClient(trust_env=False)

    lhttp = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(15.0, connect=5.0))  # live voice only: the key never shares a client

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if app.state.live:
            await app.state.live.shutdown()  # no conversation outlives a redeploy
        await lhttp.aclose()
        await http.aclose()
        await ghttp.aclose()
        await phttp.aclose()

    app = FastAPI(title="ma-sikamnoo", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.engine = get_engine(settings.ai_engine, settings.openai_api_key, settings.openai_model)  # unknown engine: startup error
    app.state.stt = Stt(settings.openai_api_key, settings.openai_stt_model, long_model=settings.openai_stt_model_long) if settings.ai_engine == "openai" and settings.openai_api_key else None  # None: the route answers 503 and the browser falls back
    app.state.live = Live(settings.openai_api_key, settings.openai_live_model, settings.live_voice_name, settings.live_max_seconds, lhttp) if settings.live_voice and settings.openai_api_key else None  # None: the routes answer 404
    app.state.agent_model = AgentModel(settings.openai_api_key, settings.openai_model) if app.state.live else None  # None: the agent answers with the typed fallback
    app.state.agent_limiters = (RateLimiter(20), RateLimiter(settings.agent_user_daily, 86400.0), RateLimiter(settings.agent_global_daily, 86400.0))  # turns: per user per minute and day, everyone per day
    app.state.agent_replies = {}
    app.state.agent_unrelated, app.state.agent_ending = {}, set()  # api/agent: unrelated turns in a row per live session
    app.state.live_limiters = (RateLimiter(5), RateLimiter(settings.live_user_daily, 86400.0), RateLimiter(settings.live_global_daily, 86400.0))  # per user per minute, per day, everyone per day
    get_sender(settings.messaging, settings)  # same for the message sender: bad or partial settings stop the start
    app.state.sb = SupabaseFactory(http, settings)
    app.state.calendar = Calendar(Google(ghttp, settings.google_client_id, settings.google_client_secret, settings.google_redirect_uri),
                                  Vault(settings.token_encryption_key)) if settings.calendar_enabled else None  # a bad key stops the start
    app.state.push = Push(settings.vapid_public_key, settings.vapid_private_key, settings.vapid_subject, phttp)  # its own client: a push service never sees a Supabase header; enabled only with the keys
    app.state.jwks = Jwks(http, f"{settings.auth_url}/.well-known/jwks.json")
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)  # per IP
    app.state.user_limiter = RateLimiter(settings.rate_limit_per_minute)  # per user, separate from the IP table (G-11)
    app.state.ai_limiters = (RateLimiter(10), RateLimiter(200, 86400.0))  # per user: per minute, per day (the AI routes that take free text)
    app.state.field_text_limiters = (RateLimiter(60), RateLimiter(1000, 86400.0))  # the per-field mic route: no model, so looser than ai_limiters
    app.state.stt_limiters = (RateLimiter(stt.USER_DAILY, 86400.0), RateLimiter(stt.GLOBAL_DAILY, 86400.0))  # per user, and one global key (see transcribe_audio)
    app.state.stt_slots = asyncio.Semaphore(stt.CONCURRENT)
    app.state.portal_limiter = RateLimiter(settings.portal_rate_limit_per_minute)  # per IP
    app.state.token_limiter = RateLimiter(settings.portal_rate_limit_per_minute)  # per token hash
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
              bindings.router, appointments.router, reminders.router, unsubscribe.router, calendar_api.router, news.router, push_api.router, portal.router, notifications.router, app_settings.router, terms.router, ai.router, live_api.router, agent_api.router):
        v1.include_router(r)
    app.include_router(v1)
    return app
