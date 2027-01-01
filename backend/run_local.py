"""Local app for the owner: the API and the static frontend on ONE origin, 127.0.0.1:8080 only (so no CORS).

    python run_local.py [path-to-settings-file]

Loads the settings file like run_live_tests (names only on a missing one, values never printed), refuses anything but the
DEV Supabase project, and serves /config.js built from the publishable key and URL only: the secret key never leaves the
backend. Run it from the backend folder with the venv's python."""
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import Settings
from app.main import create_app
from app.core.envfile import DEV_REF, load

HOST, PORT = "127.0.0.1", 8080
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
STATIC_DIRS = ("pages", "css", "js", "assets")  # nothing else under frontend/ (tests, specs) is ever served
# With the voice agent on, these signed-in screens may be shown in a frame of this same site, above the agent's bar (js/agentbar.js).
# Every other page (login, terms, the customer's page, the removal page) keeps refusing to be framed by anyone.
FRAMEABLE = tuple(f"/pages/{n}.html" for n in ("home", "profile", "customers", "customer", "job", "open", "appointments"))
REQUIRED = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY")


def config_js(settings: Settings, supabase_url: str | None = None) -> str:
    cfg = {"apiBase": "/api/v1", "supabaseUrl": supabase_url or settings.supabase_url, "supabasePublishableKey": settings.publishable_key, "site": settings.site, "customerEmail": settings.customer_email,
           "portalBase": settings.portal_base_url}
    if settings.live_voice and settings.openai_api_key:
        cfg["live"] = {"maxSeconds": settings.live_max_seconds}  # the page shows the conversation button only then
    return "window.MS_CONFIG=" + json.dumps(cfg) + ";\n"


def csp(supabase_url: str) -> str:
    u = urlparse(supabase_url)
    origin = f"{u.scheme}://{u.netloc}"
    return ("default-src 'self'; connect-src 'self' " + origin + "; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'; object-src 'none'")


def mount_frontend(app: FastAPI, settings: Settings, frontend: Path = FRONTEND, supabase_url: str | None = None,
                   extra: dict[str, Path] | None = None, hosts: list[str] | None = None) -> FastAPI:
    """Static pages, /config.js and the security headers. `supabase_url` / `extra` are for the offline E2E server only."""
    policy = csp(supabase_url or settings.supabase_url)

    @app.get("/config.js", include_in_schema=False)
    async def config():
        return Response(config_js(settings, supabase_url), media_type="application/javascript", headers={"Cache-Control": "no-store"})

    @app.get("/", include_in_schema=False)
    async def root():
        return RedirectResponse("/pages/home.html")

    @app.get("/sw.js", include_in_schema=False)  # the service worker must sit at the root to cover the whole app; it caches nothing (see frontend/sw.js)
    async def sw():
        return FileResponse(frontend / "sw.js", media_type="text/javascript")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def manifest():
        return FileResponse(frontend / "manifest.webmanifest", media_type="application/manifest+json")

    for name in STATIC_DIRS:
        app.mount(f"/{name}", StaticFiles(directory=frontend / name, check_dir=False), name=name)  # StaticFiles refuses ../
    for prefix, folder in (extra or {}).items():
        app.mount(prefix, StaticFiles(directory=folder), name=prefix.strip("/"))

    @app.middleware("http")
    async def headers(request: Request, call_next):
        res = await call_next(request)
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["X-Frame-Options"] = "DENY"
        res.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"  # ignored over plain http (localhost)
        res.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=(), payment=()"
        if request.url.path.startswith("/api/"):  # the API's own guard sets cache and referrer headers
            res.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        else:
            res.headers["Content-Security-Policy"] = policy
            if settings.live_voice and settings.openai_api_key and request.url.path in FRAMEABLE:
                res.headers["X-Frame-Options"] = "SAMEORIGIN"
                res.headers["Content-Security-Policy"] = policy.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
            res.headers["Referrer-Policy"] = "no-referrer"
            res.headers["Cache-Control"] = "no-store"
        return res

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts or ["127.0.0.1", "localhost"])  # outermost: a foreign Host never reaches a route

    return app


def main() -> int:
    here = Path(__file__).resolve().parent
    load(Path(sys.argv[1]) if len(sys.argv) > 1 else here / ".env")
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        print("missing settings:", ", ".join(missing))
        return 2
    if f"//{DEV_REF}." not in os.environ["SUPABASE_URL"]:  # the local app writes real rows: DEV only
        print("refused: SUPABASE_URL is not the DEV project")
        return 2
    settings = Settings.from_env()
    import uvicorn
    app = mount_frontend(create_app(settings), settings)
    print(f"http://{HOST}:{PORT}/  (Ctrl+C to stop)")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
