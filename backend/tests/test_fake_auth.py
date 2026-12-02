"""The fake Supabase Auth the browser E2E relies on: tokens it mints must be accepted by the real backend."""
import httpx

from tests.conftest import KEY
from tests.fake_supabase import PUB, URL


def call(fake, method, route, body=None, query="", token=None):
    h = {"apikey": PUB, "content-type": "application/json", **({"authorization": f"Bearer {token}"} if token else {})}
    import json
    return fake.handle(httpx.Request(method, f"{URL}/auth/v1/{route}{query}", headers=h, content=json.dumps(body or {})))


def test_minted_token_works_against_the_backend(fake, client):
    fake.signing_key = KEY
    s = call(fake, "POST", "signup", {"email": "A@x.co", "password": "secret123"}).json()
    h = {"Authorization": f"Bearer {s['access_token']}"}
    assert client.get("/api/v1/profile", headers=h).status_code == 404  # first login: no profile yet
    assert client.put("/api/v1/profile", json={"full_name": "יוסי"}, headers=h).status_code == 200
    assert client.get("/api/v1/profile", headers=h).json()["full_name"] == "יוסי"
    r = call(fake, "POST", "token", {"refresh_token": s["refresh_token"]}, "?grant_type=refresh_token").json()
    assert client.get("/api/v1/profile", headers={"Authorization": f"Bearer {r['access_token']}"}).status_code == 200
    assert call(fake, "POST", "token", {"refresh_token": s["refresh_token"]}, "?grant_type=refresh_token").status_code == 400  # rotated


def test_auth_errors(fake):
    fake.signing_key = KEY
    call(fake, "POST", "signup", {"email": "a@x.co", "password": "secret123"})
    assert call(fake, "POST", "signup", {"email": "a@x.co", "password": "secret123"}).json()["error_code"] == "user_already_exists"
    assert call(fake, "POST", "signup", {"email": "b@x.co", "password": "123"}).json()["error_code"] == "weak_password"
    assert call(fake, "POST", "token", {"email": "a@x.co", "password": "nope"}, "?grant_type=password").json()["error_code"] == "invalid_credentials"
    assert call(fake, "POST", "recover", {"email": "ghost@x.co"}).status_code == 200  # no account enumeration
    fake.autoconfirm = False
    assert "access_token" not in call(fake, "POST", "signup", {"email": "c@x.co", "password": "secret123"}).json()
    assert call(fake, "POST", "token", {"email": "c@x.co", "password": "secret123"}, "?grant_type=password").json()["error_code"] == "email_not_confirmed"
