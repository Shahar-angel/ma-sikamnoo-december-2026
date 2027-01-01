"""What is decided without the model (docs/VOICE_AGENT_PLAN.md): short orders, one price, a new person, being late, and questions
with one fixed answer. Each returns a proposal for the agent's own catalogue or a sentence built from the server's records; None = the model."""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from uuid import UUID

from app.agents import hebrew as H
from app.services.agent import appguide, catalogue as C, lead, pick
from app.services.agent.spoken import _durations
from app.services.supabase import eq

LINK_ASKED = re.compile(r"(?:קישור|לינק)[^.?!]{0,30}?(?<![א-ת])(?:תקף|בתוקף|פג|פעיל)|(?:כמה זמן|עד מתי)[^.?!]{0,30}(?:קישור|לינק)")
VAT_WHERE = re.compile(r"(?:איפה|איך)[^.?!]{0,30}(?:משנים|משנה|לשנות|מגדירים|להגדיר|קובעים)[^.?!]{0,30}מע\"?מ")
AHEAD = re.compile(r"(?<![א-ת])איך (?:זה |העבודה )?(?:מתקדם|מתקדמים|ממשיך|ממשיכים)(?![א-ת])")
AGREED = re.compile(r"מה (?:בדיוק )?(?:הוא |היא |הם )?(?:אישר|אישרה|אישרו)(?![א-ת])|מה (?:כתוב|יש|כלול)(?: שם)? ב(?:הצעה|הצעת המחיר)|(?:בהצעה|על ההצעה)[^.?!]{0,20}מה (?:כתוב|יש)")
LATE = re.compile(r"(?<![א-ת])(?:מאחר|מאחרת|אאחר|מתעכב|מתעכבת|באיחור|תקוע בפקק|תקועה בפקק)(?![א-ת])")
PURE_TIME = re.compile(r"^[\s.,!]*(?:ב|בערך |איזה |עוד )?(?:(?:רבע|חצי) שעה|שעה(?: וחצי| ורבע)?|שעתיים|(?:[0-9]{1,3}|[א-ת]+(?: ו[א-ת]+)?) (?:דקות|דקה|שעות))[\s.,!]*$")
SEND = re.compile(r"^[\s.,!]*(?:אז |טוב |יאללה )?(?:תשלח|שלח|תשלחי|לשלוח)(?: (?:לו|לה|את זה|את ההצעה))?[\s.,!]*$")
STARTED = re.compile(r"^[\s.,!]*(?:אז |טוב )?(?:התחלתי|התחלנו|מתחיל|מתחילה)(?: לעבוד| את העבודה)?[\s.,!]*$")
DONE = re.compile(r"^[\s.,!]*(?:אז |טוב )?(?:גמרתי|סיימתי|גמרנו|סיימנו)(?: את העבודה)?[\s.,!]*$")
CLOSE = re.compile(r"^[\s.,!]*(?:אז |טוב )?(?:סגור|תסגור|לסגור|תסגרי)(?: את העבודה)?[\s.,!]*$")
PRICE_FILL = {"הצעה", "הצעת", "מחיר", "של", "על", "תכין", "להכין", "תרשום", "שקל", "שקלים", 'ש"ח', "₪", "פלוס", "ועוד", "בתוספת", "בלי", "ללא", "לפני", 'מע"מ', "זה", "אז", "טוב"}
FILLER = {"עכשיו", "אז", "טוב", "ועוד", "אוקיי", "וגם", "תוסיף", "את"}
DELETE_CUSTOMER = re.compile(r"(?:תמחק|למחוק|תסיר|להסיר)[^.?!]{0,12}(?<![א-ת])(?:את )?ה?לקוח(?:ה)?(?![א-ת])")
HAVE_ANY = re.compile(r"^[\s.,]*(?:יש לי|יש) (?:כבר )?(?:לקוחות|עבודות)[\s?.!]*$")
FOR_WHOM = re.compile(r"(?:תעדכן|לעדכן|עדכן) (?:ללקוחה? |ל)((?!ה)[א-ת]{2,} [א-ת]{2,}) (?:את )?ה?(?:טלפון|כתובת|מייל|אימייל)")
NOT_A_NAME = {"טלפון", "הטלפון", "מספר", "המספר", "שלו", "שלה", "שלי", "תעדכן", "עדכן", "כתובת", "לקוח", "לקוחה", "חדש", "חדשה", "תרשום", "תוסיף", "תשלח", "זה", "הוא", "היא", "כן", "לא"}
RECENT = timedelta(minutes=30)
JUST_DUE = timedelta(minutes=20)  # a visit whose hour has just passed cannot be moved any more (the database refuses)
OPEN_JOB = ("open", "awaiting_customer_approval", "awaiting_action", "in_progress")


# ---- subjects that are not the app's (docs/VOICE_AGENT_PLAN.md). Only the obvious ones, and any tie to the work wins; in doubt the model decides.
UNRELATED = re.compile(
    r"(?<![א-ת])(?:(?:ספר|ספרי|תספר|תספרי|תגיד)(?: לי| לנו)? (?:איזה |עוד )?(?:בדיחה|סיפור|חידה)|תצחיק אותי|בדיחה טובה"
    r"|(?:תכתוב|כתוב|תחבר|תמציא)(?: לי)? (?:איזה )?(?:שיר|קוד|סיפור|פואמה|מאמר|חיבור)(?![א-ת])|(?:תשיר|תנגן|תשמיע)(?: לי)?(?![א-ת])|שיר לי(?![א-ת])"
    r"|מי (?:ניצח|זכה|הבקיע|ינצח)|תוצאות (?:ה)?(?:כדורגל|כדורסל|ליגה)|ראש הממשלה|למי להצביע|מה דעתך על (?:הממשלה|הבחירות|הפוליטיקה)"
    r"|(?:תן|תביא)(?: לי)? מתכון|מתכון ל|איך (?:מבשלים|אופים)|ה?הורוסקופ|מה המזל (?:שלי|היום)|מה (?:היא )?(?:בירת|עיר הבירה)|מי המציא"
    r"|תמליץ(?: לי)?(?: על)? (?:סרט|סדרה|מסעדה)|איזה סרט|על (?:ה)?(?:ממשלה|בחירות|קואליציה)|בדיחה(?![א-ת])|איך מכינים (?:שקשוקה|עוגה|אורז|מרק|פסטה|חומוס|חלה|פיצה|סלט)"
    r"|ו?איזה (?:חום|קור)(?![א-ת])|מזג (?:ה)?אוויר[^.?!]{0,20}מה אתה אומר|שיעורי בית|תעזור ל(?:ילד|ילדה|בן|בת) שלי|כמה זה איקס"
    r"|מזל (?:טלה|שור|תאומים|סרטן|אריה|בתולה|מאזניים|עקרב|קשת|גדי|דלי|דגים))")
INSIST = re.compile(r"^[\s.,!]*(?:נו|אוף|בחייך|יאללה נו|באמת רק)(?![א-ת])")  # after we already led back: asking again for the same thing
WORK = re.compile(
    r"[0-9]|(?<![א-ת])[ובהלמשכ]{0,2}(?:לקוח|לקוחה|לקוחות|עבודה|עבודות|ביקור|אבחון|הצעה|מחיר|הערה|תזכורת|מועד|תאריך|כתובת|טלפון|תשלום|שקל|שקלים|חשבון|תוספת|פרופיל|עסק|מייל"
    r"|אישור|קישור|הודעה|וואטסאפ|תמונה|חומרים|ספק|אצל|שלו|שלה|מחר|מחרתיים|שעה|שבוע|תרשום|לרשום|תקליט|תזכיר|תקבע|לקבוע|תזיז|להזיז|תדחה|תבטל|לבטל|תשלח|לשלוח"
    r"|תוסיף|תעדכן|תפתח|אישר|שילם)(?![א-ת])")
DROPPING = re.compile(r"^[\s.,!]*(?:(?:טוב|אז|נו)[\s,]+)?(?:(?:עזוב|עזבי|לא משנה|תשכח מזה|תשכחי מזה|לא עכשיו|סבבה|יאללה)[\s.,!]*)+$")
HEALTH = re.compile(r"(?:איזה|כמה) (?:כדור|כדורים|אקמול)|איזו תרופה|כואב לי[^.?!]{0,30}[?,.] ?(?:מה לקחת|מה עושים)")
COMMAND = re.compile(r"תרשום|לרשום|תפתח|לפתוח|תקבע|לקוח(?:ה)? חדש|עבודה חדשה|הצעה|תעדכן|תזכיר")  # then the words are work, whatever they say
EMERGENCY = re.compile(r"(?<![א-ת])(?:הצילו|התחשמל|התחשמלה|ריח (?:חזק )?(?:של )?גז|דליפת גז|נפל מהגג|נפל מהסולם|התחשמלתי|נפצעתי|אני מדמם|אני מדממת|לא נושם|לא נושמת|יש שריפה|פרצה שריפה)(?![א-ת])")
THANKS = re.compile(r"^[\s.,!]*(?:(?:תודה(?: רבה)?|אחלה תודה|יישר כוח|(?:באמת )?אתה (?:הכי )?(?:חכם|תותח|אלוף|מלך|גאון)(?: שיש)?|באמת)[\s,.!]*)+$")
HARD_DAY = re.compile(r"שום דבר לא הולך|גמור מעייפות|מת מעייפות|עייף מת|אין לי כוח|נמאס לי|איזה יום (?:קשה|מזעזע)")
HOW_ARE = re.compile(r"^[\s.,!]*(?:(?:היי|שלום|אהלן)[\s,]+)?(?:מה שלומך|מה שלומכם|מה איתך|איך אתה|מה הולך)[\s?.!]*$")


FREE_TEXT = {"text", "visit_note", "summary", "description", "title", "items", "estimate_lines", "scope"}


async def unrelated(c, heard: str, items: list[dict]) -> bool:
    """A joke, a song, the football: nothing in the words ties it to the work, and no question of ours is open."""
    asked = {c.asked["key"] if c.asked else "", *(k for i in items for k, _ in i["result"].get("missing", []))}
    if DROPPING.match(heard):
        return False
    again = INSIST.match(heard) and len(heard.split()) <= 8 and c.led_back
    if not (UNRELATED.search(heard) or again) or WORK.search(heard) or asked & FREE_TEXT:  # words we asked for are never thrown away
        return False
    said = pick.words_of(heard)
    people = (await c.api.get("/customers?limit=100"))["items"]
    jobs = (await c.api.get("/work-orders?limit=100"))["items"]
    known = " ".join([x["full_name"] + " " + (x.get("address") or "") for x in people] + [w["title"] + " " + (w.get("address") or "") for w in jobs])
    return not said & set(H.tokens(known))


async def last_saved(c, minutes: timedelta = RECENT) -> list[dict]:
    """The items confirmed a moment ago, newest first."""
    rows = await c.sb.select("ai_tasks", {"owner_id": eq(UUID(c.user_id)), "task_type": "eq.agent", "status": "eq.confirmed", "order": "created_at.desc", "limit": "10"})
    fresh = datetime.now(timezone.utc) + timedelta(days=7) - minutes  # expires_at is the last change + store.TTL
    live = [r for r in rows if r["result"] and r.get("expires_at") and datetime.fromisoformat(r["expires_at"]) >= fresh]
    return [r["result"] for r in sorted(live, key=lambda r: r["expires_at"], reverse=True)]


async def job_in_hand(c) -> dict | None:
    """The job meant when none is named: the one on screen, the one just saved in this conversation, the only open one."""
    if wid := c.ids.get("work_order_id"):
        return await c.api.maybe(f"/work-orders/{wid}")
    if cid := c.ids.get("customer_id"):
        mine = [w for w in (await c.api.get("/work-orders?limit=100"))["items"] if w["customer_id"] == cid and w["status"] in OPEN_JOB]
        return mine[0] if len(mine) == 1 else None
    if len(c.turns) > 1:
        for r in await last_saved(c):
            wid = r.get("work_order_id") or ((r.get("page") or "").split("job.html?id=") + [None])[1]
            if wid and (wo := await c.api.maybe(f"/work-orders/{wid}")):
                return wo
    live = [w for w in (await c.api.get("/work-orders?limit=100"))["items"] if w["status"] in OPEN_JOB]
    return live[0] if len(live) == 1 else None


async def _named(c, heard: str) -> bool:
    people = (await c.api.get("/customers?limit=100"))["items"]
    words = pick.words_of(heard)
    return any(words & set(H.tokens(x["full_name"])) for x in people)


async def priced_job(c, items: list[dict]) -> dict | None:
    """The job a bare price belongs to. An open card names it; without one, the job in hand only if nobody else was spoken of since."""
    if items:
        whose = {i["result"].get("for_customer") for i in items} - {None}
        if len(whose) != 1:
            return None
        wids = {i["result"].get("work_order_id") for i in items} - {None}
        if len(wids) != 1:
            wids = [w["id"] for w in (await c.api.get("/work-orders?limit=100"))["items"] if w["customer_id"] in whose and w["status"] in OPEN_JOB]
        return await c.api.maybe(f"/work-orders/{next(iter(wids))}") if len(wids) == 1 else None
    wo = await job_in_hand(c)
    if wo and not c.ids:
        people = (await c.api.get("/customers?limit=100"))["items"]
        for t in reversed(c.turns[:-1]):
            if named := {x["id"] for x in people if set(H.tokens(x["full_name"])) <= pick.words_of(t["text"])}:
                return wo if wo["customer_id"] in named else None
    return wo


def one_price(heard: str) -> dict | None:
    """"הצעה חמש מאות פלוס מעמ": the word, one sum and nothing else -> the VAT said ({} when none)."""
    toks = H.tokens(heard)
    if not {"הצעה", "הצעת"} & set(toks):
        return None
    spans = H.amounts(toks)
    used = {i for a in spans for i in range(a["start"], a["end"])}
    if len(spans) != 1 or not spans[0]["value"] or any(t not in PRICE_FILL and t.strip(".,!?") for i, t in enumerate(toks) if i not in used):
        return None
    vat = H.vat(toks)
    return {"add_vat": vat == "add"} if vat else {}


def new_person(heard: str) -> dict | None:
    """"דניאל רז, 050-7654321, מזגן": a full name, a whole phone number and perhaps the job."""
    parts = [p.strip(" .") for p in heard.split(",") if p.strip(" .")]
    if len(parts) not in (2, 3, 4):
        return None
    name, phone = parts[0].split(), H.phone_from_speech(H.tokens(parts[1]))
    while name and name[0] in FILLER:  # "עכשיו רז אמיר"
        name = name[1:]
    if not (2 <= len(name) <= 3) or not phone or NOT_A_NAME & set(name) or not all(re.fullmatch(r"[א-ת'\"-]{2,}", w) for w in name):
        return None
    extra = {}
    for part in parts[2:]:  # a part that ends in a number is the address ("הדס אחת"), the other one is the job
        words = part.split()
        key = "address" if words[-1].isdigit() or words[-1] in H.W else "title"
        if key in extra or len(words) > 6 or key == "title" and re.search(r"[0-9]", part):
            return None
        extra[key] = part
    return {"customer_name": " ".join(name), "customer_phone": phone, **extra}


async def proposal(c, heard: str, items: list[dict], shown: list[dict]) -> tuple[str, dict] | None:
    """(action, args) when the words can only mean one thing."""
    if not c.profile:
        return None
    late = next((i for i in items if i["result"]["action"] == "move_visit" and any(k == "delay_minutes" or k == "starts_at" for k, _ in i["result"].get("missing", []))), None)
    minutes = _durations(H.tokens(heard))[0]
    if late and PURE_TIME.match(heard) and len(minutes) == 1:
        r = late["result"]
        c.sure = r.get("for_customer")
        return "move_visit", {"item_id": late["id"], "work_order_id": r.get("work_order_id"), "appointment_id": r.get("appointment_id"), "delay_minutes": minutes.pop()}
    if LATE.search(heard) and not c.ids.get("work_order_id") and not c.ids.get("customer_id") and not await _named(c, heard):
        got = (await c.api.get(f"/appointments?from={quote(c.now.isoformat())}&to={quote((c.now + timedelta(days=2)).isoformat())}&limit=30"))["items"]
        if nxt := next((a for a in sorted(got, key=lambda a: a["starts_at"]) if a["status"] not in ("cancelled", "declined", "completed")), None):
            c.sure = nxt["customer_id"]
            return "move_visit", {"work_order_id": nxt["work_order_id"], "appointment_id": nxt["id"], **({"delay_minutes": minutes.pop()} if len(minutes) == 1 else {})}
    if (person := new_person(heard)) and not await _named(c, person["customer_name"]):
        return ("open_job" if "title" in person else "create_customer"), (person if "title" in person else {"full_name": person["customer_name"], "phone": person["customer_phone"], **({"address": person["address"]} if "address" in person else {})})
    drafts = [i for i in items if i["result"]["action"] == "draft_estimate" and i["result"].get("work_order_id")] if SEND.match(heard) else []
    if on_screen := [i for i in drafts if any(s["id"] == str(i["id"]) for s in shown)]:
        drafts = on_screen
    if len(drafts) > 1:
        return None  # two prices wait and neither is the one on the screen: never picked here
    if drafts:
        draft = drafts[0]["result"]
        c.sure = draft.get("for_customer")
        return "send_estimate", {"work_order_id": draft["work_order_id"]}
    vat = one_price(heard)
    if vat is not None and (wo := await priced_job(c, items)):
        value = H.last_amount(H.tokens(heard))  # the sum of these words alone, not a phone number said before
        c.sure = wo["customer_id"]
        return "draft_estimate", {"work_order_id": wo["id"], "items": [{"kind": "labor", "description": wo["title"], "amount": str(value)}], **vat}
    order = next((k for k, rx in (("send", SEND), ("start", STARTED), ("finish", DONE), ("close_job", CLOSE)) if rx.match(heard)), None)
    if order and not shown and not items and not c.ids.get("work_order_id") and (wo := await job_in_hand(c)):  # on a job screen the model sees the job
        c.sure = wo["customer_id"]
        if order == "send" and await C._latest(c, wo["id"], "agreements", ("draft",)):  # a written price that never left comes first
            return "send_estimate", {"work_order_id": wo["id"]}
        item = lead.find(await lead.board(c), {"work_order_id": wo["id"]})
        step = item and lead.proposal(item, await C.records(c, wo["id"], "appointments"))
        fits = {"send": ("send_estimate", "send_again"), "start": ("start_work",), "finish": ("finish_job",), "close_job": ("close_job",)}[order]
        if step and step[0] in fits:
            return step
        if order != "send":  # not its turn yet: the plan itself says what comes first; never "which customer?"
            return fits[0], {"work_order_id": wo["id"]}
    return None


def _sum(i: dict) -> str:
    return f" ₪{i['amount']}" if i.get("amount") else ""


CUSTOMER_ASKS = re.compile(r"(?=.*(?:שאלה|משהו|לשאול|שואל))(?=.*(?:איפה|איך|יכול)).*(?<![א-ת])ו?(?:הוא|היא|ה?לקוח(?:ה|ות|ים)?) (?:[^ .?!]+ ){0,2}(?:כותב|כותבת|לכתוב|שואל|שואלת|לשאול)(?![א-ת])")
DELETE_ACCOUNT = re.compile(r"(?:(?:ת?מחק|תמחקו|תמחוק|למחוק|מחיקת)[^.?!]{0,8}?(?<![א-ת])(?:את )?(?:ה?חשבון(?! ה?סופי| של(?!י))|ה?משתמש שלי)|(?:לסגור|תסגור|לבטל|תבטל|ביטול)(?: לי)? (?:את )?ה?חשבון שלי)(?![א-ת])")


async def answer(c, heard: str) -> tuple[str, str | None] | None:
    """(sentence, page to open) for a question with one true answer."""
    if LATE.search(heard) and not c.ids.get("work_order_id") and not c.ids.get("customer_id") and not await _named(c, heard):
        got = (await c.api.get(f"/appointments?from={quote((c.now - JUST_DUE).isoformat())}&to={quote(c.now.isoformat())}&limit=30"))["items"]
        if due := next((a for a in got if a["status"] not in ("cancelled", "declined", "completed")), None):  # never the visit after it
            cust = await c.api.maybe(f"/customers/{due['customer_id']}") or {}
            at = H.to_local(datetime.fromisoformat(due["starts_at"])).strftime("%H:%M")
            return f"הביקור אצל {lead.short(cust.get('full_name') or 'הלקוח')} נקבע ל-{at}, והשעה כבר עברה, אז אי אפשר להזיז אותו. פתחתי את כרטיס הלקוח, ומשם כותבים בוואטסאפ או מתקשרים.", C._u("customer", id=due["customer_id"])
    if DELETE_ACCOUNT.search(heard):
        return "אין כפתור למחיקת החשבון. פונים למפעיל (הכתובת בעמוד הפרטיות).", None
    if CUSTOMER_ASKS.search(heard):
        return "בקישור הלקוח רק מאשר או לא מאשר. שאלות הוא שואל בוואטסאפ או בטלפון.", None
    if DELETE_CUSTOMER.search(heard):  # M7: there is no such button anywhere
        return "אי אפשר למחוק לקוח מהאפליקציה. אם צריך להסיר את הפרטים, פונים למפעיל (הכתובת בעמוד הפרטיות).", None
    if HAVE_ANY.search(heard) and not (await c.api.get("/customers?limit=1"))["items"]:  # M14
        return "עדיין אין לקוחות. " + ("להוסיף את הראשון? אומרים שם, טלפון וכתובת." if c.profile else "קודם הפרופיל, ואז הלקוח הראשון. איך קוראים לכם?"), None
    if (m := FOR_WHOM.search(heard)) and not (set(m[1].split()) & NOT_A_NAME) and not await _named(c, m[1]):
        return f"לא מצאתי את {m[1]}. להוסיף לקוח חדש?", None
    if LINK_ASKED.search(heard):
        return appguide.LINK_LIFE.split(". ")[0] + ".", None  # only what was asked
    if VAT_WHERE.search(heard):
        return 'ברירת המחדל למע"מ נמצאת בפרופיל. בהצעה אחת משנים אותה בתוך ההצעה.', C._u("profile")
    if AHEAD.search(heard):
        item = lead.find(await lead.board(c), c.ids)
        return "הדרך: ביקור, הצעה, אישור הלקוח, עבודה וסיום." + (f" {lead.opening(item)}" if item else ""), None
    if AGREED.search(heard) and (c.ids.get("work_order_id") or c.ids.get("customer_id")) and (wo := await job_in_hand(c)):
        if await _named(c, heard) and (await c.api.maybe(f"/customers/{wo['customer_id']}") or {}).get("full_name", "") not in heard:
            return None
        ag = await C._latest(c, wo["id"], "agreements", ("draft", "pending", "approved", "rejected"))
        if not ag:
            return None
        cust = await c.api.maybe(f"/customers/{wo['customer_id']}") or {}
        state = {"draft": "עוד לא נשלחה", "pending": "מחכה לתשובה", "approved": "אושרה", "rejected": "לא אושרה"}[ag["status"]]
        lines = ", ".join(f"{lead.short(i['description'])}{_sum(i)}" for i in (ag.get("items") or [])[:6])
        extra = [x for x in await C.records(c, wo["id"], "changes") if x["status"] == "approved"]
        more = "".join(f" תוספת שאושרה: {lead.short(x['description'])}, ₪{x['additional_amount']}." for x in extra[:3])
        c.money_asked = True
        return f"בהצעה של {lead.short(cust.get('full_name') or 'הלקוח')} ({state}): {lines}. סך הכול ₪{ag['total_amount']}.{more}", None
    return None
