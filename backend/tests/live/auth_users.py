"""Creates a throwaway Supabase user through the Auth admin API and signs it in. Failures never leak secrets:
messages carry only the step, the HTTP status and Supabase's short error_code (or the exception class name)."""
import re
import secrets
import uuid

import httpx
import pytest

_CODE = re.compile(r"^[a-z0-9_]{1,60}$")


def _fail(step: str, detail: str):
    pytest.fail(f"{step} failed: {detail}", pytrace=False)


def _code(r: httpx.Response) -> str:
    try:
        c = r.json().get("error_code")
    except (ValueError, AttributeError):
        return "unknown"
    return c if isinstance(c, str) and _CODE.match(c) else "unknown"


def _post(client, step, url, **kw) -> httpx.Response:
    try:
        r = client.post(url, **kw)
    except Exception as e:  # noqa: BLE001 - only the class name may surface
        raise pytest.fail.Exception(f"{step} failed: network error {type(e).__name__}", pytrace=False) from None
    if r.status_code != 200:
        _fail(step, f"status {r.status_code}, error_code {_code(r)}")
    return r


def create_user(client: httpx.Client, url: str, publishable_key: str, secret_key: str) -> dict:
    """Secret keys (sb_secret_...) are not JWTs: sent in `apikey` only, like app/services/supabase.py does.
    example.test is fine here: the admin API sends no email and skips public-signup email validation."""
    url = url.rstrip("/")
    email, password = f"live-{uuid.uuid4().hex[:12]}@example.test", secrets.token_urlsafe(24)
    _post(client, "create user", f"{url}/auth/v1/admin/users", headers={"apikey": secret_key},
          json={"email": email, "password": password, "email_confirm": True})
    r = _post(client, "login", f"{url}/auth/v1/token", params={"grant_type": "password"},
              headers={"apikey": publishable_key}, json={"email": email, "password": password})
    try:
        token = r.json().get("access_token")
    except (ValueError, AttributeError):
        token = None
    if not isinstance(token, str) or not token:
        _fail("login", "no access_token in response")
    return {"Authorization": f"Bearer {token}"}
