"""Cloud entry (Railway): the API and the pages on one origin, like run_local.py, but on 0.0.0.0:$PORT.
Settings come from the service's environment variables only (no settings file). Allowed hosts: the Railway public domain
plus ALLOWED_HOSTS (comma separated); a foreign Host header is refused before any route."""
import os
import sys

from app.core.config import Settings
from app.main import create_app
from run_local import REQUIRED, mount_frontend


def hosts() -> list[str]:
    h = [x.strip() for x in os.environ.get("ALLOWED_HOSTS", "").split(",") if x.strip()]
    if os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
        h.append(os.environ["RAILWAY_PUBLIC_DOMAIN"])
    return h + ["healthcheck.railway.app"]  # Railway's health probe host


def main() -> int:
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        print("missing settings:", ", ".join(missing))  # names only, never values
        return 2
    os.environ.setdefault("TRUST_PROXY", "true")  # this entry only runs behind Railway's proxy: client_ip() takes the rightmost X-Forwarded-For
    settings = Settings.from_env()
    if gaps := settings.production_gaps():  # the accessibility statement and the privacy page would show placeholders
        print("missing site details for ENV=production:", ", ".join(gaps))  # names only
        return 2
    from app.core import logs
    logs.setup()
    import uvicorn
    app = mount_frontend(create_app(settings), settings, hosts=hosts())
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), log_level="warning", proxy_headers=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
