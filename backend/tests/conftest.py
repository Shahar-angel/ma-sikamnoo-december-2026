import json
import logging
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.fake_supabase import PUB, SECRET, URL, FakeSupabase

KID = "kid-1"
SECRET_VALUE = SECRET
ORIGIN = "https://app.example.test"
KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())
A, B = str(uuid.uuid4()), str(uuid.uuid4())


def jwk(key, kid):
    d = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    return {**d, "kid": kid, "alg": "ES256", "use": "sig"}


def make_token(sub=A, key=KEY, kid=KID, alg="ES256", **over):
    claims = {"sub": sub, "aud": "authenticated", "iss": f"{URL}/auth/v1", "role": "authenticated",
              "exp": int(time.time()) + 600, **over}
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid} if kid else {})


def hdr(sub=A, **kw):
    return {"Authorization": f"Bearer {make_token(sub, **kw)}"}


def settings(**kw):
    kw.setdefault("portal_base_url", "https://portal.example.test")
    return Settings(supabase_url=URL, publishable_key=PUB, secret_key=SECRET_VALUE, allowed_origins=(ORIGIN,), **kw)


@pytest.fixture
def fake():
    f = FakeSupabase(KEY.public_key(), KID)
    f.jwks_keys = [jwk(KEY, KID)]
    for sub in (A, B):  # profiles exist for both owners
        f.tables["profiles"].append({"id": sub, "full_name": "x", "phone": None, "business_name": None, "vat_mode": "add", "diagnosis_enabled": True,
                                     "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"})
    return f


@pytest.fixture
def make_client(fake):
    clients = []

    def make(**kw):
        c = TestClient(create_app(settings(**kw), fake.transport()), raise_server_exceptions=False)
        c.__enter__()
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture
def caplog_all(caplog):
    caplog.set_level(logging.DEBUG)
    return caplog
