"""A scripted understanding model and a conversation driver for the agent tests and the exam. No provider is called."""
import json
import uuid

import httpx

from app.services.live import Live
from tests.conftest import A, hdr

API = "/api/v1"


def call(name: str, **args) -> dict:
    return {"type": "function_call", "call_id": str(uuid.uuid4()), "name": name, "arguments": json.dumps(args, ensure_ascii=False)}


def text(s: str) -> dict:
    return {"type": "message", "text": s}


class Script:
    """Each step() answers with the next entry: a list of outputs, a function(messages) -> list, or an exception to raise."""

    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []

    def add(self, *steps):
        self.steps += steps

    async def step(self, instructions, items, tools):
        self.seen.append((instructions, list(items), tools))
        got = self.steps.pop(0) if self.steps else [text("")]
        if isinstance(got, BaseException):
            raise got
        return (got(items) if callable(got) else got), 100, 20


def live_on(client, script=None):
    """Turn the voice agent on in a test client: the understanding model is scripted, the voice provider is never reached."""
    async def closed(*_):
        return True
    client.app.state.live = Live("sk-test", "gpt-live-1.2", "meridian", 600, httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))), ws_close=closed)
    client.app.state.agent_model = script
    return client


class Talk:
    """One conversation: keeps the transcript and the card on screen, as the page does."""

    def __init__(self, client, who=A, screen="home", ids=None):
        self.client, self.who, self.screen, self.ids, self.turns, self.cards, self.last = client, who, screen, ids or {}, [], [], None
        self.subject = False  # opened from the microphone beside a customer

    def send(self, said=None, start=False, request_id=None) -> dict:
        if said is not None:
            self.turns.append({"who": "user", "text": said})
        body = {"request_id": request_id or str(uuid.uuid4()), "transcript": self.turns[-24:], "screen": self.screen, "ids": self.ids,
                "cards": [{"id": c["id"], "rev": c["rev"]} for c in self.cards], "start": start,
                "subject": self.subject, "offer": None if start else (self.last or {}).get("offer")}
        r = self.client.post(f"{API}/agent/turn", json=body, headers=hdr(self.who))
        assert r.status_code == 200, r.text
        self.last = r.json()
        self.cards = self.last["cards"]
        self.turns.append({"who": "agent", "text": self.last["say"][:1500]})
        return self.last

    def press(self, card=None):
        card = card or self.cards[0]
        return self.client.post(f"{API}/agent/approve", json={"id": card["id"], "rev": card["rev"]}, headers=hdr(self.who))
