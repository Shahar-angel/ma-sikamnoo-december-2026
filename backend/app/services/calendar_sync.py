"""Google Calendar for a professional: connecting, disconnecting and the one-shot worker that writes the queue (round 4).
The database decides what is queued and hands each job out once (claim_calendar_jobs); this module writes the event and records
the result (finish_calendar_job). Access tokens live in memory for one run only; the refresh token exists only encrypted.
A calendar failure never changes an appointment: it ends as a code on the job and, for a broken grant, on the connection.
Logs carry ids, counters and codes only."""
import logging
import time
from collections import Counter
from datetime import datetime

from app.core.errors import AppError
from app.services.google_calendar import Google, GoogleError, Vault, event_body, event_id, new_pkce, new_state, state_hash

log = logging.getLogger("app")

# Invariant with the database's 15 minute reclaim of a running job: a run starts no new job after BUDGET seconds, and one job is a few
# Google calls with 10 second timeouts, so a job we are still working on is never handed out again.
BATCH = 10
MAX_BATCHES = 20
BUDGET = 240.0
_now = time.monotonic
BAD_STATE = AppError(400, "invalid_state", "הקישור לחיבור היומן אינו תקף או שפג תוקפו. התחילו מחדש")
_CALLBACK_ERRORS = {
    "scope_missing": "לא אושרה ההרשאה הנדרשת ליומן. התחילו מחדש ואשרו את ההרשאה",
    "no_refresh_token": "גוגל לא החזירה הרשאה קבועה. התחילו מחדש",
    "invalid_grant": "הקוד לחיבור היומן אינו תקף. התחילו מחדש",
}


class Calendar:
    """What the app keeps for Google: the client and the vault, built once at startup."""

    def __init__(self, google: Google, vault: Vault):
        self.google, self.vault = google, vault


async def start(factory, cal: Calendar, owner) -> str:
    verifier, challenge = new_pkce()
    state = new_state()
    await factory.service().rpc("create_calendar_state", {"p_hash": state_hash(state), "p_owner": str(owner),
                                                          "p_verifier": cal.vault.seal(owner, verifier)})
    return cal.google.auth_url(state, challenge)


async def connect(factory, cal: Calendar, owner, code: str, state: str) -> None:
    sv = factory.service()
    rows = await sv.rpc_rows("consume_calendar_state", {"p_hash": state_hash(state), "p_owner": str(owner)})
    if not rows:
        raise BAD_STATE  # unknown, used, expired, or made for someone else
    try:
        verifier = cal.vault.unseal(owner, rows[0]["verifier_encrypted"])
        refresh, access = await cal.google.exchange_code(code, verifier)
    except GoogleError as e:
        log.warning("calendar connect failed %s", e.code)
        if e.code in _CALLBACK_ERRORS:
            raise AppError(400, e.code, _CALLBACK_ERRORS[e.code])
        raise AppError(502, "calendar_failed", "החיבור ליומן נכשל. נסו שוב מאוחר יותר")
    try:
        old = await sv.rpc_rows("get_calendar_connection", {"p_owner": str(owner)})
        # a reconnect keeps its calendar (if it is not ours any more the worker finds out and makes a new one); a first connect makes it
        calendar_id = (old[0]["calendar_id"] if old else None) or await cal.google.create_calendar(access)
        # The previous refresh token is overwritten, never revoked: for the same account and client a revoke can end the whole grant,
        # the new token included. Google keeps at most 100 per account and client and drops the oldest.
        await sv.rpc("save_calendar_connection", {"p_owner": str(owner), "p_token": cal.vault.seal(owner, refresh), "p_calendar_id": calendar_id})
    except (GoogleError, AppError) as e:
        await cal.google.revoke(refresh)  # nothing was kept: do not leave a grant behind
        log.warning("calendar connect failed %s", getattr(e, "code", "unknown"))
        raise AppError(502, "calendar_failed", "החיבור ליומן נכשל. נסו שוב מאוחר יותר")


async def disconnect(factory, cal: Calendar | None, owner) -> bool:
    """Revokes at Google as far as possible (only when the feature is configured), then deletes the connection and the token whether
    or not that worked. Returns whether Google confirmed the revoke. Events already written stay in the calendar."""
    sv = factory.service()
    revoked = False
    rows = await sv.rpc_rows("get_calendar_connection", {"p_owner": str(owner)}) if cal else []
    if rows:
        try:
            revoked = await cal.google.revoke(cal.vault.unseal(owner, rows[0]["token_encrypted"]))
        except GoogleError:
            pass
    await sv.rpc("disconnect_calendar", {"p_owner": str(owner)})
    return revoked


async def _apply(cal: Calendar, row: dict, access: str) -> None:
    eid = event_id(row["appointment_id"])
    if row["action"] == "delete" or row["appointment_status"] in ("cancelled", "declined"):
        await cal.google.delete_event(access, row["calendar_id"], eid)
    else:
        await cal.google.upsert_event(access, row["calendar_id"], eid, event_body(row))


async def _job(sv, cal: Calendar, row: dict, tokens: dict) -> tuple[str, str | None]:
    """The result of one job: (done|retry|failed|skipped, code)."""
    owner = row["owner_id"]
    key = (owner, row["token_encrypted"])  # an access token belongs to one stored grant: a replaced token never reuses it
    try:
        datetime.fromisoformat(str(row["starts_at"]).replace("Z", "+00:00"))
        for attempt in (0, 1):
            try:
                if key not in tokens:
                    old = cal.vault.unseal(owner, row["token_encrypted"])
                    tokens[key], new = await cal.google.refresh(old)
                    if new:  # Google rotated it: keep the new one, encrypted
                        try:
                            await sv.rpc("set_calendar_state", {"p_owner": owner, "p_calendar_id": None, "p_status": None, "p_code": None,
                                                               "p_token": cal.vault.seal(owner, new)})
                        except AppError as e:  # not lost silently: the old token then stops working and the next run asks for a reconnect
                            log.error("calendar token rotation not saved: owner %s %s", owner, e.code)
                await _apply(cal, row, tokens[key])
                return "done", None
            except GoogleError as e:
                if e.code == "unauthorized" and attempt == 0:
                    tokens.pop(key, None)  # the access token was refused: refresh once
                    continue
                raise
    except GoogleError as e:
        if e.code in ("invalid_grant", "bad_token"):  # the grant is gone, or the stored token does not open: the owner must reconnect
            tokens.pop(key, None)
            await sv.rpc("set_calendar_state", {"p_owner": owner, "p_calendar_id": None, "p_status": "needs_reconnect", "p_code": e.code[:40], "p_token": None})
            return "skipped", "reconnect"
        if e.code == "calendar_missing":  # the user deleted our calendar: make a new one, the database queues everything again
            if tokens.get(("cal", owner)) == row["calendar_id"]:
                return "retry", "calendar_recreated"  # a job of the same batch already made a new one; the queue was refilled
            try:
                tokens[("cal", owner)] = row["calendar_id"]
                new_id = await cal.google.create_calendar(tokens[key])
                await sv.rpc("set_calendar_state", {"p_owner": owner, "p_calendar_id": new_id, "p_status": None, "p_code": None, "p_token": None})
                return "retry", "calendar_recreated"
            except GoogleError as e2:
                return ("retry" if e2.retry else "failed"), e2.code
        return ("retry" if e.retry else "failed"), e.code
    except (KeyError, ValueError, TypeError):
        return "failed", "bad_data"
    return "failed", "unknown"


async def run_once(factory, cal: Calendar, limit: int = BATCH) -> Counter:
    """claim -> write -> finish, in batches until nothing is due or BUDGET seconds passed. Returns counters only."""
    sv = factory.service()
    n: Counter = Counter()
    tokens: dict = {}
    empty = 0
    t0 = _now()
    for _ in range(MAX_BATCHES):
        if _now() - t0 > BUDGET:
            break
        rows = await sv.rpc_rows("claim_calendar_jobs", {"p_limit": limit})
        empty = 0 if rows else empty + 1  # rows skipped inside the database are not returned: stop only after two empty batches
        for row in rows:
            n["claimed"] += 1
            if _now() - t0 > BUDGET:  # out of time: left running, the database hands it out again after its reclaim window
                n["deferred"] += 1
                continue
            try:
                result, code = await _job(sv, cal, row, tokens)
            except AppError:  # the database could not be reached while handling it: the job is picked up again after its 15 minute reclaim
                n["finish_errors"] += 1
                log.error("calendar job %s: state not recorded", row.get("id"))
                continue
            n[result] += 1
            log.info("calendar job %s %s %s", row.get("id"), result, code or "-")
            try:
                recorded = await sv.rpc("finish_calendar_job", {"p_id": row["id"], "p_result": result, "p_code": code})
            except AppError:
                recorded = False
            if not recorded:
                n["finish_errors"] += 1
                log.error("calendar job %s: result not recorded", row.get("id"))
        if empty >= 2:
            break
    return n
