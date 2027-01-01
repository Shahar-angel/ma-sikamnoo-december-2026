"""Web Push (RFC 8030 + RFC 8291 aes128gcm + VAPID RFC 8292) with the cryptography and PyJWT libraries already pinned: no new dependency.
Keys come from VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY / VAPID_SUBJECT; without them push is simply off and nothing else changes.
Sending is best effort and runs after the customer's request has been answered: a failure here never reaches the customer."""
import base64
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlparse
from uuid import UUID

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.services.supabase import any_ids, eq

log = logging.getLogger("app")
# the push services browsers use; a subscription to any other host is refused (the server would otherwise POST to an address the client chose)
HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
MAX_DEVICES = 10


def b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def known_host(endpoint: str) -> bool:
    u = urlparse(endpoint)
    h = u.hostname or ""
    return u.scheme == "https" and not u.username and not u.password and u.port in (None, 443) and any(h == d or h.endswith("." + d) for d in HOSTS)


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


def encrypt(payload: bytes, p256dh: str, auth: str) -> bytes:
    """RFC 8291 aes128gcm: one record, the body is salt | record size | key id (our ephemeral public key) | ciphertext."""
    ua_pub, auth_secret = b64d(p256dh), b64d(auth)
    eph = ec.generate_private_key(ec.SECP256R1())
    as_pub = eph.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = eph.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = HKDF(hashes.SHA256(), 32, auth_secret, b"WebPush: info\x00" + ua_pub + as_pub).derive(shared)
    salt = os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    ct = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)  # 0x02: the last (only) record
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_pub)]) + as_pub + ct


def valid_keys(public: str, private: str) -> bool:
    try:
        key = ec.derive_private_key(int.from_bytes(b64d(private), "big"), ec.SECP256R1())
        pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return len(b64d(private)) == 32 and b64e(pub) == public
    except ValueError:
        return False


class Push:
    def __init__(self, public_key: str, private_key: str, subject: str, http):
        self.public_key, self.subject, self.http = public_key, subject, http
        self._key = ec.derive_private_key(int.from_bytes(b64d(private_key), "big"), ec.SECP256R1()) if public_key else None

    @property
    def enabled(self) -> bool:
        return self._key is not None

    async def send(self, sub: dict, payload: dict) -> int:
        """Returns the push service's status (201 sent; 404 and 410: the subscription is gone). 0: could not reach it."""
        if not known_host(sub["endpoint"]):  # checked again here: a row is never trusted to name the host
            return 0
        u = urlparse(sub["endpoint"])
        token = jwt.encode({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": self.subject}, self._key, algorithm="ES256")
        try:
            body = encrypt(json.dumps(payload, ensure_ascii=False).encode(), sub["p256dh"], sub["auth"])  # a bad key fails this device only
            r = await self.http.post(sub["endpoint"], content=body, timeout=10, follow_redirects=False, headers={
                "Authorization": f"vapid t={token}, k={self.public_key}", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                "TTL": "86400", "Urgency": "normal"})
            return r.status_code
        except Exception:
            return 0


# the short Hebrew line for each customer action; the customer's first name is the only personal detail
TEXT = {"approved": "אישר/ה את ההצעה", "rejected": "דחה/תה את ההצעה", "confirm": "אישר/ה את הביקור", "decline": "דחה/תה את הביקור",
        "feedback": "השאיר/ה משוב"}


async def wanted(sb, owner_id) -> bool:
    """The account's one choice (settings). Not asked, or "no": nothing subscribes and nothing is sent."""
    rows = await sb.select("profiles", {"id": eq(owner_id), "select": "notifications"})
    return bool(rows) and rows[0].get("notifications") is True


async def notify_owner(state, owner_id: UUID, work_order_id: UUID, kind: str) -> None:
    """Background task. Never raises."""
    try:
        push = state.push
        if not push.enabled:
            return
        sv = state.sb.service()
        if not await wanted(sv, owner_id):
            return
        delivered = False
        subs = await sv.select("push_subscriptions", {"owner_id": eq(owner_id), "disabled_at": "is.null", "order": "created_at.desc", "limit": str(MAX_DEVICES)})
        if not subs:
            return
        name = "לקוח"
        wo = await sv.select("work_orders", {"id": eq(work_order_id), "select": "customer_id"})
        if wo:
            c = await sv.select("customers", {"id": eq(UUID(str(wo[0]["customer_id"]))), "select": "full_name"})
            if c and c[0]["full_name"].strip():
                name = c[0]["full_name"].split()[0][:30]
        payload = {"title": "מה סיכמנו", "body": f"{name} {TEXT.get(kind, 'ענה/תה')}", "url": f"/pages/job.html?id={work_order_id}", "tag": str(work_order_id)}
        for s in subs:
            status = await push.send(s, payload)
            delivered = delivered or 200 <= status < 300
            if status in (404, 410):
                await sv.update("push_subscriptions", {"id": eq(UUID(str(s["id"])))}, {"disabled_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        if delivered and kind in ("confirm", "decline"):  # an appointment answer: its queued e-mail is not needed
            # shortcut: a sender run in the second between the answer and this call still e-mails too; delay 'response' rows if that shows up
            await sv.rpc("response_pushed", {"p_owner_id": str(owner_id), "p_work_order_id": str(work_order_id)})
    except Exception as e:
        log.warning("push failed: %s", type(e).__name__)  # the type only, never the subscription


async def notify_customer(state, owner_id: UUID, work_order_id: UUID, waiting: bool) -> None:
    """Background task after the professional sent, moved or cancelled something. Only devices that saved the job and turned notifications on.
    The lock screen gets the business name and one of two lines: no amount, address or job detail. Never raises."""
    try:
        push = state.push
        if not push.enabled:
            return
        sv = state.sb.service()
        tokens = await sv.select("portal_tokens", {"work_order_id": eq(work_order_id), "owner_id": eq(owner_id), "kind": "eq.app", "revoked_at": "is.null"})
        wo = await sv.select("work_orders", {"id": eq(work_order_id), "owner_id": eq(owner_id)})
        now = datetime.now(timezone.utc)
        links = await sv.select("portal_tokens", {"work_order_id": eq(work_order_id), "owner_id": eq(owner_id), "kind": "eq.link", "revoked_at": "is.null"})
        # joined phones of this customer, after the saved jobs: a phone with both is told once, and opens the job.
        # Only for a job that was sent: otherwise the phone has nothing to show for it.
        if wo and any(datetime.fromisoformat(t["expires_at"]) > now for t in links):
            from app.services.portal import phone_group  # portal imports this module
            _, group = await phone_group(sv, owner_id, UUID(str(wo[0]["customer_id"])))
            tokens += await sv.select("portal_tokens", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "kind": "eq.member", "revoked_at": "is.null"})
        biz, sent = None, set()
        for t in tokens:
            if datetime.fromisoformat(t["expires_at"]) <= now:
                continue
            mine = {"token_id": eq(UUID(str(t["id"]))), "disabled_at": "is.null"}
            for s in await sv.select("customer_push_subscriptions", mine):
                if s["endpoint"] in sent:
                    continue
                sent.add(s["endpoint"])
                if biz is None:
                    p = (await sv.select("profiles", {"id": eq(owner_id)}) or [{}])[0]
                    biz = (p.get("business_name") or p.get("full_name") or "בעל המקצוע")[:60]
                status = await push.send(s, {"title": "מה סיכמנו", "body": f"{biz}: {'מחכה לך תשובה' if waiting else 'יש עדכון'}",
                                             "url": "/pages/my.html?list=1" if t["kind"] == "member" else f"/pages/portal.html?app={t['id']}", "tag": f"c-{work_order_id}"})
                if status in (404, 410):
                    await sv.update("customer_push_subscriptions", mine, {"disabled_at": now.isoformat()})
    except Exception as e:
        log.warning("customer push failed: %s", type(e).__name__)


async def take_over(factory, owner_id: UUID, h: str, p256dh: str, auth: str) -> bool:
    """A known browser (turned off before, or used by another account) now belongs to this owner again. False: it is a new browser."""
    return bool(await factory.service().update("push_subscriptions", {"endpoint_hash": f"eq.{h}"},
                                               {"owner_id": str(owner_id), "p256dh": p256dh, "auth": auth, "disabled_at": None}))  # h is a local sha256 hex digest


def queue(request, owner_id, work_order_id, kind: str) -> None:
    """Called by the portal services: runs after the response (the route's BackgroundTasks, attached by the attach_after dependency)."""
    bg = getattr(request.state, "after", None)
    if bg is not None:
        bg.add_task(notify_owner, request.app.state, UUID(str(owner_id)), UUID(str(work_order_id)), kind)
