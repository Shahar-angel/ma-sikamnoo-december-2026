"""Security review 18.12: the sender never trusts a stored row to name the host, and one bad key never stops the other devices."""
import asyncio

import httpx

from app.services import push
from tests.test_owner_notes import ua, vapid_pair


def test_sender_refuses_unknown_host_and_survives_a_bad_key():
    hits = []

    async def handler(req):
        hits.append(str(req.url))
        return httpx.Response(201)

    pub, priv = vapid_pair()
    p = push.Push(pub, priv, "mailto:a@example.test", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    _, kp, ka = ua()
    for bad in ("https://internal.example:8443/x", "https://evil.test/fcm.googleapis.com/x", "https://u@fcm.googleapis.com/x"):
        assert asyncio.run(p.send({"endpoint": bad, "p256dh": kp, "auth": ka}, {"body": "x"})) == 0
    assert hits == []
    assert asyncio.run(p.send({"endpoint": "https://fcm.googleapis.com/fcm/send/a", "p256dh": "A" * 87, "auth": ka}, {"body": "x"})) == 0  # off-curve key: this device only
    assert asyncio.run(p.send({"endpoint": "https://fcm.googleapis.com/fcm/send/a", "p256dh": kp, "auth": ka}, {"body": "x"})) == 201
