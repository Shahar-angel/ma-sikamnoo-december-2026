"""AI routes. They write ai_tasks only (user JWT). Confirm and dismiss mark the task; neither creates or changes anything else."""
import logging
import re
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, UploadFile
from pydantic import ValidationError

from app.api.deps import db, get_work_order
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.services.quota import daily_quota
from app.models.ai import AiStatus, AiTask
from app.agents import hebrew as H, opening as O
from app.agents.extract import phone as ph
from app.agents.mock import MockEngine
from app.schemas.ai import CheckPermissionIn, ConfirmIn, DraftIn, FieldTextIn, FieldTextOut, ItemsVoiceIn, ProposeIn, TaskOut, VoiceIn
from app.services import ai_voice as voice, audit, ai, files, stt
from app.services.supabase import Supabase, eq

router = APIRouter(tags=["ai"])
log = logging.getLogger("app")


AI_USER_DAILY, AI_GLOBAL_DAILY = 200, 2000  # model calls per user, and for everyone, per day (Postgres counters, see daily_quota)


async def ai_limit(request: Request, user: AuthUser = Depends(current_user)) -> None:
    for lim in request.app.state.ai_limiters:
        lim.hit(f"ai:{user.id}")
    await daily_quota(request, f"ai:{user.id}", AI_USER_DAILY)
    await daily_quota(request, "ai:all", AI_GLOBAL_DAILY)

async def field_text_limit(request: Request, user: AuthUser = Depends(current_user)) -> None:
    for lim in request.app.state.field_text_limiters:
        lim.hit(f"ft:{user.id}")


WO = "/work-orders/{work_order_id}/ai"


@router.post("/ai/propose-work-order", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def propose(body: ProposeIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    # the text itself is never stored as an input; only its length is referenced
    return await ai.run_task(request, sb, user, AiTask.propose_work_order, None, f"text:{len(body.text)}", {"text": body.text, "now": voice.now()},
                             lambda d: voice.enrich_propose(sb, d))


_EMAIL_WORDS = (("שטרודל", "@"), ("סטרודל", "@"), ("נקודה", "."), ("קו תחתון", "_"), ("מקף", "-"), ("גימייל", "gmail"), ("ג'ימייל", "gmail"), ("ג׳ימייל", "gmail"), ("קום", "com"), ("וואלה", "walla"), ("ואלה", "walla"), ("הוטמייל", "hotmail"), ("יאהו", "yahoo"), ("אאוטלוק", "outlook"), ("קו", "co"), ("איי אל", "il"))


def spoken_email(text: str) -> str:
    t = text.strip()
    for w, r in _EMAIL_WORDS:
        t = t.replace(w, f" {r} ")
    t = "".join(t.split())
    return t if "@" in t and "." in t.split("@")[-1] else text


_EN_SYMBOLS = ((r"\bat\b", "@"), (r"\bdot\b", "."), (r"\bunderscore\b", "_"), (r"\b(?:dash|hyphen|minus)\b", "-"))
_EMAIL_EN = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.[a-z]{2,}$")


def email_en(text: str) -> str | None:
    """"Shahar at gmail dot com" -> shahar@gmail.com. English only: any other character (a Hebrew word that slipped in), or a result that is not an address, gives None
    and the field stays as it was."""
    t = text.strip().lower().rstrip(".,;!? ")
    for rx, sym in _EN_SYMBOLS:
        t = re.sub(rx, f" {sym} ", t)
    t = "".join(t.split())
    return t if len(t) <= 254 and t.isascii() and _EMAIL_EN.fullmatch(t) else None


def group_fields(kind: str, text: str) -> dict[str, str]:
    """A group said in one breath -> the parts that were said. profile: the opening's own profile rules (name, business, phone); person: a name and a phone."""
    name, phone = H.person_from_speech(text)
    if kind == "person":
        return {k: v for k, v in (("name", name), ("phone", phone)) if v}
    _, _, d = MockEngine()._profile({"text": text})
    got = {k: d[k]["value"] for k in ("full_name", "business_name", "phone") if d.get(k) and d[k]["value"]}
    if "full_name" not in got and name and not got.get("business_name"):
        got["full_name"] = name  # only a name, said without "קוראים לי"
    if "phone" not in got and phone:
        got["phone"] = phone
    if got.get("phone"):
        got["phone"] = ph(got["phone"]) or got["phone"]  # 0521234567 -> 052-1234567
    return got


@router.post("/ai/field-text", response_model=FieldTextOut, dependencies=[Depends(field_text_limit)])
async def field_text(body: FieldTextIn, request: Request, user: AuthUser = Depends(current_user)):
    """One re-recorded card field: "אפס חמש ארבע..." -> 054-..., "מאה וחמישים" -> 150. Not understood: the text as said. Nothing stored. No model, except the profile and person groups."""
    toks = H.tokens(body.text)
    if body.kind == "phone":
        return {"value": H.phone_from_speech(toks) or body.text}
    if body.kind == "amount":
        v = H.last_amount(toks)
        return {"value": f"{v.normalize():f}" if v is not None else body.text}
    if body.kind == "email":  # English only: "shahar at gmail dot com" -> shahar@gmail.com; anything else is "" (the field is not filled)
        return {"value": email_en(body.text) or ""}
    if body.kind in ("profile", "person"):
        got = None
        eng = request.app.state.engine
        if getattr(eng, "enabled", False):  # the model reads the messy sentence; it counts under the daily AI quota; no quota, a failure or an invalid answer: the rules
            try:
                await daily_quota(request, f"ai:{user.id}", AI_USER_DAILY)
                await daily_quota(request, "ai:all", AI_GLOBAL_DAILY)
                got = await eng.group(body.kind, body.text)
            except AppError:
                got = None
        return {"value": body.text, "fields": got if got is not None else group_fields(body.kind, body.text)}
    if body.kind == "datetime":
        d, t = O.when_parts(body.text, voice.now())
        return {"value": body.text, "date": d, "time": t}
    return {"value": body.text}


@router.post("/ai/transcribe-audio", dependencies=[Depends(ai_limit)], max_body_size=stt.MAX_AUDIO + files.FRAMING)
async def transcribe_audio(request: Request, file: UploadFile, long: bool = False, lang: Literal["he", "en"] = "he", user: AuthUser = Depends(current_user)):
    """One recording (webm, ogg, mp4/m4a, wav; up to 4 MB, 120 s) -> {"text"}. long=true (the opening, the visit notes) uses the stronger model. Nothing stored; neither audio nor text is logged.
    Not configured (no key, or AI_ENGINE is not openai): 503 stt_unavailable, and the browser falls back to its own recognizer or to typing.
    Paid calls are capped per user and for everyone per day, and only a few run at once (429 / 503 stt_busy): a stolen account cannot empty the OpenAI account."""
    engine = request.app.state.stt
    if engine is None:
        raise AppError(503, "stt_unavailable", "התמלול אינו זמין כרגע. אפשר להקליד")
    data = await file.read(stt.MAX_AUDIO + 1)
    if len(data) > stt.MAX_AUDIO:
        raise AppError(413, "payload_too_large", "ההקלטה ארוכה מדי. אפשר להקליט קצר יותר או להקליד")
    found = files.detect(data[:32])
    declared = (file.content_type or "").split(";")[0].strip().lower()
    if not found or found[0] not in stt.ALLOWED or not declared.startswith(("audio/", "video/webm", "video/mp4")):  # both the content and the label must be a recording
        raise AppError(415, "unsupported_file_type", "סוג ההקלטה אינו נתמך. אפשר להקליד")
    if len(data) < stt.MIN_AUDIO:
        return {"text": ""}
    slots = request.app.state.stt_slots
    if slots.locked():  # a refused call costs nothing: the quota is charged only when a slot is free
        raise AppError(503, "stt_busy", "התמלול עמוס כרגע. נסו שוב בעוד רגע, או הקלידו")
    per_user, everyone = request.app.state.stt_limiters
    per_user.hit(f"stt:{user.id}")
    everyone.hit("stt:all")
    t0 = time.monotonic()
    async with slots:  # charged only while holding a slot: a call that waited or was refused costs no quota
        await daily_quota(request, f"stt:{user.id}", stt.USER_DAILY)
        await daily_quota(request, "stt:all", stt.GLOBAL_DAILY)
        try:
            text = await engine.transcribe(data, found[0], long=long, lang=lang)
        except Exception as e:  # noqa: BLE001 - the class name only: the provider's message can echo request data
            log.warning("stt failed bytes=%d error=%s", len(data), type(e).__name__)
            raise AppError(502, "stt_failed", "התמלול נכשל. אפשר לנסות שוב או להקליד") from None
    log.info("stt ok bytes=%d long=%s ms=%d chars=%d", len(data), long, int((time.monotonic() - t0) * 1000), len(text))
    return {"text": text[:4000]}


@router.post("/ai/propose-visit", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def propose_visit(body: VoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """"קבע אבחון לאלדד ביום שלישי בעשר" -> customer candidates, kind and time. Confirm returns {customer_id, kind, starts_at} for the normal visit route."""
    return await ai.run_task(request, sb, user, AiTask.visit, None, f"text:{len(body.text)}", {"text": body.text, "now": voice.now()},
                             lambda d: voice.enrich_visit(sb, d))


@router.post("/ai/propose-profile", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def propose_profile(body: VoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """"קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567" -> a proposal; confirm returns the said fields for PUT /profile. The owner's own profile row must exist
    (ai_tasks.owner_id references it), so this is for editing a profile, not for the very first save."""
    return await ai.run_task(request, sb, user, AiTask.profile, None, f"text:{len(body.text)}", {"text": body.text})


@router.post(WO + "/analyze", response_model=TaskOut, status_code=201)
async def analyze(work_order_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask.analyze, work_order_id, "events", await ai.analyze_data(sb, work_order_id))


@router.post(WO + "/check-permission", response_model=TaskOut, status_code=201)
async def check_permission(work_order_id: UUID, body: CheckPermissionIn, request: Request, user: AuthUser = Depends(current_user),
                           sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    data = await ai.permission_data(sb, work_order_id, body.change_id, body.permission_id)
    return await ai.run_task(request, sb, user, AiTask.check_permission, work_order_id, f"change:{body.change_id}", data)


@router.post(WO + "/draft", response_model=TaskOut, status_code=201)
async def draft(work_order_id: UUID, body: DraftIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    wo = await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask(body.kind), work_order_id, body.kind,
                             await ai.draft_data(sb, wo, body.kind, body.notes))


@router.post(WO + "/estimate", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def estimate(work_order_id: UUID, body: ItemsVoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """Items, VAT, overrun cap and when to fix, from one spoken text. A proposal for the agreements route; the answer to "מתי מתקנים?" is sent
    again together with the first text."""
    await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask.estimate, work_order_id, f"text:{len(body.text)}", {"text": body.text, "now": voice.now(), "previous": [p.model_dump() for p in body.previous] if body.previous else None})


@router.post(WO + "/change", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def change(work_order_id: UUID, body: ItemsVoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """One extra job: its price with VAT against the overrun that is left (read from the summary). Suggests; applies nothing."""
    await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask.change, work_order_id, f"text:{len(body.text)}", {"text": body.text, "now": voice.now(), "previous": [p.model_dump() for p in body.previous] if body.previous else None},
                             voice.change_enricher(sb, work_order_id))


@router.post("/appointments/{appointment_id}/ai/reschedule", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def reschedule(appointment_id: UUID, body: VoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    rows = await sb.select("appointments", {"id": eq(appointment_id)})  # own (RLS), else 404
    if not rows:
        raise NOT_FOUND
    if rows[0]["status"] == "cancelled":
        raise AppError(409, "invalid_state", "הפגישה בוטלה")
    return await ai.run_task(request, sb, user, AiTask.reschedule, UUID(rows[0]["work_order_id"]), f"appointment:{appointment_id}",
                             {"text": body.text, "now": voice.now()}, voice.reschedule_enricher(rows[0]))


@router.post(WO + "/completion", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def completion(work_order_id: UUID, body: VoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """A two-line summary of what was said. It never completes the work order."""
    await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask.completion, work_order_id, f"text:{len(body.text)}", {"text": body.text})


@router.post("/ai/lookup", response_model=TaskOut, status_code=201, dependencies=[Depends(ai_limit)])
async def lookup(body: VoiceIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await ai.run_task(request, sb, user, AiTask.lookup, None, f"text:{len(body.text)}", {"text": body.text, "now": voice.now()},
                             lambda d: voice.enrich_lookup(sb, d))


@router.post("/attachments/{attachment_id}/transcribe", response_model=TaskOut, status_code=201)
async def transcribe(attachment_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    rows = await sb.select("attachments", {"id": eq(attachment_id)})  # own (RLS), else 404
    if not rows:
        raise AppError(404, "not_found", "הפריט לא נמצא")
    if not rows[0]["file_type"].startswith("audio/"):
        raise AppError(422, "not_audio", "אפשר לתמלל רק הקלטה")
    return await ai.run_task(request, sb, user, AiTask.transcribe, UUID(rows[0]["work_order_id"]), f"attachment:{attachment_id}",
                             {"file_type": rows[0]["file_type"]})


@router.post("/ai/tasks/{task_id}/confirm", response_model=TaskOut)
async def confirm(task_id: UUID, request: Request, body: ConfirmIn | None = None, user: AuthUser = Depends(current_user),
                  sb: Supabase = Depends(db)):
    pre = await ai._one(sb, "ai_tasks", {"id": eq(task_id)})  # own tasks only (RLS)
    pf = None
    if pre["status"] == AiStatus.completed:  # a wrong choice is refused before anything is marked
        try:
            pf = voice.prefill(pre["task_type"], pre["result"]["data"], body.customer_id if body else None)
        except (KeyError, TypeError, IndexError, ValidationError):  # a result that was edited or is malformed
            raise AppError(422, "invalid_task", "תוצאת המשימה אינה תקינה")
    row = await ai.set_status(sb, task_id, {AiStatus.completed}, AiStatus.confirmed)
    if row["work_order_id"]:
        await audit.record(request.app.state.sb, user.id, row["work_order_id"], "professional", "ai_task_confirmed", {"task": row["task_type"]})
    out = TaskOut.model_validate(row)
    out.prefill = pf  # data for the normal route; nothing is created here
    return out


@router.post("/ai/tasks/{task_id}/dismiss", response_model=TaskOut)
async def dismiss(task_id: UUID, sb: Supabase = Depends(db)):
    return await ai.set_status(sb, task_id, {AiStatus.completed, AiStatus.needs_clarification, AiStatus.failed}, AiStatus.dismissed)
