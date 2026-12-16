"""Stage-flow round: the long model for the opening, a 120 s recording fits, the daily caps and the concurrency limit of POST /ai/transcribe-audio."""
import asyncio
import os

from app.core.config import Settings
from app.core.ratelimit import RateLimiter
from app.services import stt
from tests.fake_supabase import PUB, URL as SB
from tests.test_stt import URL, WEBM, up, with_fake
from tests.conftest import hdr


def test_long_flag_uses_the_stronger_model_and_default_is_the_cheap_one(client):
    f = with_fake(client)
    client.app.state.ai_limiters = ()
    assert client.post(URL + "?long=true", files={"file": ("rec", WEBM, "audio/webm")}, headers=hdr()).status_code == 200
    assert up(client).status_code == 200
    assert [c["model"] for c in f.calls] == ["gpt-4o-transcribe", "gpt-4o-mini-transcribe"]
    assert "ש\"ח" in f.calls[0]["prompt"] and "מע\"מ" in f.calls[0]["prompt"] and "רעננה" in f.calls[0]["prompt"]


def test_120_seconds_fit_and_the_limit_is_consistent(client):
    assert stt.MAX_AUDIO >= 120 * 250 * 1000 // 8  # 120 s even at 250 kbps
    f = with_fake(client)
    assert up(client, WEBM + b"\0" * (1024 * 1024)).status_code == 200 and len(f.calls) == 1  # about 130 s at 64 kbps
    assert up(client, WEBM + b"\0" * (stt.MAX_AUDIO + 10)).status_code == 413


def test_per_user_daily_cap_and_global_cap(client):
    with_fake(client)
    client.app.state.ai_limiters = ()
    client.app.state.stt_limiters = (RateLimiter(3, 86400.0), RateLimiter(100, 86400.0))
    assert [up(client).status_code for _ in range(5)] == [200, 200, 200, 429, 429]
    client.app.state.stt_limiters = (RateLimiter(100, 86400.0), RateLimiter(2, 86400.0))
    assert [up(client).status_code for _ in range(3)] == [200, 200, 429]


def test_too_many_at_once_is_503_stt_busy(client):
    with_fake(client)
    sem = asyncio.Semaphore(1)
    client.app.state.stt_slots = sem
    client.app.state.ai_limiters = ()
    asyncio.new_event_loop().run_until_complete(sem.acquire())  # the only slot is taken
    r = up(client)
    assert r.status_code == 503 and r.json()["error"]["code"] == "stt_busy"


def test_defaults_are_per_user_60_and_global_cap():
    assert stt.USER_DAILY == 60 and stt.GLOBAL_DAILY >= 1000 and stt.CONCURRENT >= 1


def test_long_model_setting():
    old = dict(os.environ)
    try:
        os.environ.update({"SUPABASE_URL": SB, "SUPABASE_PUBLISHABLE_KEY": PUB})
        os.environ.pop("OPENAI_STT_MODEL_LONG", None)
        assert Settings.from_env().openai_stt_model_long == "gpt-4o-transcribe"
        os.environ["OPENAI_STT_MODEL_LONG"] = "gpt-4o-transcribe-x"
        assert Settings.from_env().openai_stt_model_long == "gpt-4o-transcribe-x"
        os.environ["OPENAI_STT_MODEL_LONG"] = "bad model!"
        try:
            Settings.from_env()
            assert False
        except RuntimeError:
            pass
    finally:
        os.environ.clear()
        os.environ.update(old)
