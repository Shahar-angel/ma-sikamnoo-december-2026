import time

import jwt
import pytest

from tests.conftest import A, KEY, KID, OTHER_KEY, SECRET_VALUE, hdr, jwk, make_token
from tests.fake_supabase import URL

P = "/api/v1/profile"


def err(r, status, code):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code


def test_valid_token(client):
    assert client.get(P, headers=hdr()).status_code == 200


@pytest.mark.parametrize("h", [
    {}, {"Authorization": "Bearer"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer not.a.jwt"},
    {"Authorization": "Bearer " + "a" * 9000},
])
def test_missing_or_malformed(client, h):
    err(client.get(P, headers=h), 401, "unauthorized")


def test_expired(client):
    err(client.get(P, headers=hdr(exp=int(time.time()) - 3600)), 401, "unauthorized")


def test_missing_exp(client):
    err(client.get(P, headers=hdr(exp=None)), 401, "unauthorized")


@pytest.mark.parametrize("over", [{"aud": "other"}, {"iss": "https://evil.test/auth/v1"}, {"role": "anon"}, {"role": None},
                                  {"sub": "not-a-uuid"}, {"sub": None}, {"is_anonymous": True}])
def test_bad_claims(client, over):
    h = {"Authorization": "Bearer " + make_token(**over)}
    err(client.get(P, headers=h), 401, "unauthorized")


def test_wrong_signing_key(client):
    err(client.get(P, headers=hdr(key=OTHER_KEY)), 401, "unauthorized")


def test_hs256_forged_with_public_key(client):
    pub_pem = KEY.public_key().public_bytes(
        __import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).Encoding.PEM,
        __import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).PublicFormat.SubjectPublicKeyInfo)
    claims = {"sub": A, "aud": "authenticated", "iss": f"{URL}/auth/v1", "role": "authenticated", "exp": int(time.time()) + 600}
    # PyJWT refuses to sign HS256 with a PEM key, so build the token by hand the way an attacker would
    import base64, hashlib, hmac, json
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=")
    signing = b({"alg": "HS256", "typ": "JWT", "kid": KID}) + b"." + b(claims)
    sig = base64.urlsafe_b64encode(hmac.new(pub_pem, signing, hashlib.sha256).digest()).rstrip(b"=")
    err(client.get(P, headers={"Authorization": "Bearer " + (signing + b"." + sig).decode()}), 401, "unauthorized")


def test_alg_none(client):
    import base64, json
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=")
    tok = b({"alg": "none", "kid": KID}) + b"." + b({"sub": A, "aud": "authenticated", "exp": int(time.time()) + 600}) + b"."
    err(client.get(P, headers={"Authorization": "Bearer " + tok.decode()}), 401, "unauthorized")


def test_missing_kid(client):
    err(client.get(P, headers=hdr(kid=None)), 401, "unauthorized")


def test_unknown_kid_refreshes_jwks_at_most_once_per_minute(client, fake):
    assert client.get(P, headers=hdr()).status_code == 200
    assert fake.jwks_calls == 1
    for _ in range(5):
        err(client.get(P, headers=hdr(kid="nope")), 401, "unauthorized")
    assert fake.jwks_calls == 1  # first refresh happened less than 60 s ago: none for the unknown kid
    client.app.state.jwks.attempted -= 61
    fake.jwks_keys = [jwk(KEY, "kid-2")]  # key rotation
    assert client.get(P, headers=hdr(kid="kid-2")).status_code == 200
    assert fake.jwks_calls == 2


def test_jwks_down_is_502_not_401(client, fake):
    fake.fail = "jwks"
    err(client.get(P, headers=hdr()), 502, "upstream_error")


def test_rate_limit_ip_before_auth(make_client):
    c = make_client(rate_limit_per_minute=3)
    codes = [c.get(P).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    r = c.get(P)
    assert r.headers["retry-after"]
    err(r, 429, "rate_limited")


def test_rate_limit_per_user(make_client):
    c = make_client(rate_limit_per_minute=3)
    c.app.state.limiter.limit = 100  # per-IP check out of the way, per-user key still counts
    codes = [c.get(P, headers=hdr()).status_code for _ in range(2)]
    assert codes == [200, 200]


def test_x_forwarded_for_ignored_unless_trusted(make_client):
    c = make_client(rate_limit_per_minute=2)
    codes = [c.get(P, headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(3)]
    assert codes == [401, 401, 429]
    c = make_client(rate_limit_per_minute=2, trust_proxy=True)
    codes = [c.get(P, headers={"X-Forwarded-For": f"1.1.1.1, 9.9.9.{i}"}).status_code for i in range(3)]
    assert codes == [401, 401, 401]


def test_limiter_memory_is_bounded():
    from app.core import ratelimit
    lim = ratelimit.RateLimiter(10)
    for i in range(ratelimit.MAX_KEYS + 500):
        lim.hit(f"k{i}")
    assert len(lim.hits) <= ratelimit.MAX_KEYS


def test_ai_routes_limited_per_user(make_client):
    c = make_client()
    r = None
    for _ in range(11):
        r = c.post("/api/v1/ai/propose-work-order", json={"text": "דנה כהן נזילה"}, headers=hdr())
    err(r, 429, "rate_limited")
    assert r.headers["retry-after"]
