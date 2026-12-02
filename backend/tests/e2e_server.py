"""Offline server for the browser E2E (frontend/tests/e2e.mjs): the real app + the real static frontend on one free local port,
with the in-memory fake Supabase behind both the backend and, under /_sb, the Auth endpoints the pages call.

    python -m tests.e2e_server          # prints "READY http://127.0.0.1:<port>" and serves until killed

Control routes (/_ctl/...) exist only here, never in run_local.py."""
import socket
import sys
from pathlib import Path

import httpx
import uvicorn
from fastapi import Request
from fastapi.responses import PlainTextResponse, Response

from app.main import create_app
from run_local import FRONTEND, mount_frontend
from tests.conftest import KEY, KID, jwk, settings
from tests.fake_supabase import FakeSupabase

FIXTURES = FRONTEND / "tests" / "fixtures"


def build(port: int):
    fake = FakeSupabase(KEY.public_key(), KID)
    fake.jwks_keys = [jwk(KEY, KID)]
    fake.signing_key = KEY
    s = settings()
    app = create_app(s, fake.transport())
    mount_frontend(app, s, supabase_url=f"http://127.0.0.1:{port}/_sb", extra={"/fixtures": FIXTURES})

    @app.api_route("/_sb/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
    async def sb(path: str, request: Request):
        r = httpx.Request(request.method, f"{s.supabase_url}/{path}", params=request.query_params, headers=request.headers.raw, content=await request.body())
        out = fake.handle(r)
        return Response(out.content, status_code=out.status_code, media_type=out.headers.get("content-type"))

    @app.get("/_ctl/{what}/{value}", include_in_schema=False)
    async def ctl(what: str, value: str):
        if what == "ttl":
            fake.token_ttl = int(value)
        elif what == "autoconfirm":
            fake.autoconfirm = value == "1"
        elif what == "confirm":  # confirm every account (the e-mail link was clicked)
            for u in fake.users.values():
                u["confirmed"] = True
        elif what == "calls":
            return PlainTextResponse("\n".join(f"{m} {p} {q}" for m, p, q in fake.auth_log))
        return PlainTextResponse("ok")

    return app


def main() -> None:
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    print(f"READY http://127.0.0.1:{port}", flush=True)
    uvicorn.run(build(port), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
    sys.exit(0)
