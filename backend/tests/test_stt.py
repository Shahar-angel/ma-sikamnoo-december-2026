"""POST /ai/transcribe-audio with a fake OpenAI client (no network, no key): ok, empty, too big, wrong type, no auth, not configured, provider failure, rate limit, no content in logs."""
import logging
from types import SimpleNamespace as NS

from app.services.stt import Stt
from tests.conftest import hdr

URL = "/api/v1/ai/transcribe-audio"
WEBM = b"\x1aE\xdf\xa3" + b"\x00" * 2000
SAID = "ברז 199 עבודה 150 <b>x</b>"


class Fake:
    def __init__(self, text=SAID, boom=None):
        self.calls, self.text, self.boom = [], text, boom
        self.audio = NS(transcriptions=NS(create=self.create))

    async def create(self, **kw):
        self.calls.append(kw)
        if self.boom:
            raise self.boom
        return NS(text=self.text)


def up(client, data=WEBM, ctype="audio/webm", headers=None):
    return client.post(URL, files={"file": ("rec", data, ctype)}, headers=hdr() if headers is None else headers)


def with_fake(client, **kw):
    f = Fake(**kw)
    client.app.state.stt = Stt("", client=f)
    return f


def test_ok_sends_hebrew_prompt_and_returns_text(client):
    f = with_fake(client)
    r = up(client)
    assert r.status_code == 200 and r.json() == {"text": SAID}
    k = f.calls[0]
    assert k["language"] == "he" and "ברז" in k["prompt"] and k["model"] == "gpt-4o-mini-transcribe" and k["file"][2] == "audio/webm"


def test_every_allowed_type(client):
    with_fake(client)
    client.app.state.ai_limiters = ()
    for head, ctype in ((b"OggS", "audio/ogg"), (b"RIFF\0\0\0\0WAVE", "audio/wav"), (b"\0\0\0\x18ftypM4A ", "audio/mp4"), (b"\x1aE\xdf\xa3", "audio/webm;codecs=opus")):
        assert up(client, head + b"\0" * 2000, ctype).status_code == 200, ctype


def test_no_auth_is_401_before_anything(client):
    f = with_fake(client)
    assert up(client, headers={}).status_code == 401 and not f.calls


def test_not_configured_is_503_with_a_code_the_browser_knows(client):
    assert client.app.state.stt is None  # AI_ENGINE=mock in tests
    r = up(client)
    assert r.status_code == 503 and r.json()["error"]["code"] == "stt_unavailable"


def test_too_big_is_413_and_nothing_is_sent(client):
    f = with_fake(client)
    r = up(client, WEBM + b"\0" * (4 * 1024 * 1024 + 10))
    assert r.status_code == 413 and not f.calls


def test_wrong_content_or_label_is_415(client):
    f = with_fake(client)
    client.app.state.ai_limiters = ()
    assert up(client, b"%PDF-1.4" + b"\0" * 2000, "audio/webm").status_code == 415  # label says audio, content is a PDF
    assert up(client, WEBM, "text/plain").status_code == 415  # content is audio, label is not
    assert up(client, b"\xff\xd8\xff" + b"\0" * 2000, "image/jpeg").status_code == 415
    assert up(client, b"ID3" + b"\0" * 2000, "audio/mpeg").status_code == 415  # mp3 is not a recording format here
    assert not f.calls


def test_tiny_recording_is_empty_text_without_a_paid_call(client):
    f = with_fake(client)
    r = up(client, WEBM[:40])
    assert r.status_code == 200 and r.json() == {"text": ""} and not f.calls


def test_no_file_is_422(client):
    with_fake(client)
    assert client.post(URL, headers=hdr()).status_code == 422


def test_provider_failure_is_502_without_its_message(client):
    with_fake(client, boom=RuntimeError("sk-secret leaked in provider text"))
    r = up(client)
    assert r.status_code == 502 and r.json()["error"]["code"] == "stt_failed" and "secret" not in r.text


def test_rate_limit_is_the_ai_one(client):
    with_fake(client)
    codes = [up(client).status_code for _ in range(12)]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]


def test_no_audio_or_transcript_in_logs(client, caplog_all):
    with_fake(client)
    assert up(client).status_code == 200
    log = caplog_all.text
    assert "stt ok bytes=" in log and "ברז" not in log and "199" not in log


def test_stt_model_setting():
    from app.core.config import Settings
    import os
    from tests.fake_supabase import PUB, URL as SB
    env = {"SUPABASE_URL": SB, "SUPABASE_PUBLISHABLE_KEY": PUB}
    old = dict(os.environ)
    try:
        os.environ.update(env)
        os.environ.pop("OPENAI_STT_MODEL", None)
        assert Settings.from_env().openai_stt_model == "gpt-4o-mini-transcribe"
        os.environ["OPENAI_STT_MODEL"] = ""
        assert Settings.from_env().openai_stt_model == "gpt-4o-mini-transcribe"
        os.environ["OPENAI_STT_MODEL"] = "whisper-1"
        assert Settings.from_env().openai_stt_model == "whisper-1"
        os.environ["OPENAI_STT_MODEL"] = "bad model!"
        try:
            Settings.from_env()
            assert False
        except RuntimeError:
            pass
    finally:
        os.environ.clear(); os.environ.update(old)
