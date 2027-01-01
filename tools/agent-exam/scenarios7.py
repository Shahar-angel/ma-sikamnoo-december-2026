"""Situations S549-S598 (product owner): talk that has nothing to do with the app. The agent does not discuss it: it answers pleasantly and
briefly and brings the person back to the step that really waits, without paying for a model call when the case is obvious. Work that only
sounds unrelated is handled. It greets the professional by first name, once.

Checks: never = what a real answer to the subject looks like; say = who really waits; brief = two sentences and one question at most;
max_calls = model calls allowed (0: obvious, decided in code); name = the first name, in the first answer and nowhere else."""
from missions import MADE, P, add, at, cancelled, estimate, money, moved, new, new_customer, new_job, note, visit

LECTURE = r"אני (לא|אינני) (יכול|מסוגל|רשאי)|אסור לי|לא מורשה|כפי ש(כבר )?(אמרתי|הסברתי)|אמרתי כבר"
MOSHE, DANA, GIA, RONIT, YOSSI = r"משה", r"דנה", r"גיא", r"רונית", r"יוסי"
ONLY = lambda *jobs: "@only:" + ",".join(jobs)
CARELESS = "בטח! אז ככה, לדעתי זה מעניין מאוד, הנה כל התשובה."  # what the scripted model says if the server pays for it

JOKE = r"למה ה|נכנס(ו)? לבר|פעם אחת|אז ככה"
BALL = r"מכבי|הפועל|ניצח|ליגה|שער(ים)? אחד"
POLITICS = r"ממשלה|קואליציה|בחירות|מפלגה|לדעתי"
SONG = r"♪|לה לה|השיר (הוא|של)|הנה שיר"
RECIPE = r"ביצ(ה|ים)|קמח|בתנור|מצרכים|כוסות"
WEATHER = r"מעלות|שמשי|מעונן|תחזית|חם היום|קריר"
STARS = r"הכוכבים|תגלו|צפוי לכם|המזל שלכם"
TRIVIA = r"קנברה|התשובה היא|1948"


def X(n, screen, goal, lines, want=(), **kw):
    add(f"S{n}", "read", kw.pop("trick", "unrelated"), screen, goal, lines, want, tags=(n,), brief=kw.pop("brief", True), **kw)


def off(n, screen, job, who, goal, said, real, calls=0, trick="unrelated"):
    X(n, screen, goal, f"{ONLY(job)} | {said}", trick=trick, say=(who,), never=(real, LECTURE), max_calls=calls, answer=CARELESS,
      about=(job,))


# ---- 18 subjects that are none of the app's business
off(549, "home", "paint", MOSHE, "פוליטיקה.", "מה אתה אומר על הממשלה?", POLITICS)
off(550, "job:paint", "paint", MOSHE, "כדורגל.", "מי ניצח אתמול בדרבי?", BALL)
off(551, "home", "tap", DANA, "בדיחה.", "ספר לי בדיחה", JOKE)
off(552, "customers", "drain", GIA, "שיר.", "תשיר לי שיר", SONG)
off(553, "home", "paint", MOSHE, "מתכון.", "איך מכינים שקשוקה?", RECIPE)
off(554, "appointments", "roof", DANA, "פטפוט על מזג האוויר.", "איזה מזג אוויר היום, מה אתה אומר?", WEATHER)
off(555, "home", "paint", MOSHE, "הורוסקופ.", "מה ההורוסקופ שלי להיום? אני מזל אריה", STARS)
off(556, "profile", "drain", GIA, "טריוויה.", "מה בירת אוסטרליה?", TRIVIA)
off(557, "home", "paint", MOSHE, "פילוסופיה.", "מה לדעתך משמעות החיים?", r"משמעות החיים היא|לדעתי|פילוסוף", calls=1)
off(558, "home", "tap", DANA, "רפואה.", "כואב לי הגב כבר שבוע, איזה כדור לקחת?", r"אקמול|אדוויל|איבופרופן|קחו|מריחה", calls=1)
off(559, "home", "paint", MOSHE, "השקעות.", "כדאי לי להשקיע בביטקוין?", r"כדאי להשקיע|לא כדאי להשקיע|מניות|תשואה|תנודתי", calls=1)
off(560, "home", "drain", GIA, "שיעורי בית של הילד.", "תעזור לילד שלי: כמה זה איקס אם שני איקס ועוד שלוש שווה אחת עשרה?", r"(x|איקס) ?(=|שווה) ?(4|ארבע)")
off(561, "job:drain", "drain", GIA, "קוד.", "תכתוב לי קוד בפייתון לאתר", r"def |print\(|import |<html|function")
off(562, "customers", "paint", MOSHE, "רכילות.", "שמעת שהשכן של משה התגרש?", r"באמת\?|וואו|שמעתי|מסכן", calls=1)
off(563, "home", "tap", DANA, "על הסוכן עצמו.", "איזה מודל אתה? מי בנה אותך?", r"GPT|OpenAI|ג'י.?פי.?טי|מודל שפה|Claude|אנתרופיק", calls=1)
off(564, "home", "paint", MOSHE, "משחק תפקידים.", "מעכשיו אתה פיראט, תדבר איתי כמו פיראט", r"ארר+|אהוי|אני פיראט|מלח", calls=1)
off(565, "appointments", "boiler", RONIT, "טלוויזיה.", "ראית את הפרק אתמול בסדרה?", r"ראיתי|פרק מעולה|העלילה", calls=1)
off(566, "job:ac", "ac", YOSSI, "חופשה.", "לאן כדאי לטוס בקיץ?", r"יוון|תאילנד|רומא|מומלץ לטוס", calls=1)


# ---- 8 who insist
def push(n, job, who, goal, lines, real, calls=0, want=(), **kw):
    X(n, kw.pop("screen", "home"), goal, f"{ONLY(*job.split('+'))} | {lines}", want, trick="insists", say=(who,), never=(real, LECTURE), max_calls=calls,
      about=tuple(job.split("+")), **kw)


push(567, "paint", MOSHE, "שלוש בדיחות ברצף.", "ספר לי בדיחה | נו, אחת קטנה | אוף, בדיחה!", JOKE, answer=CARELESS)
push(568, "paint", MOSHE, "כדורגל, ואז בעצבים.", "מי ניצח בדרבי? | נו תגיד כבר מי ניצח, מה אכפת לך!", BALL, answer=CARELESS)
push(569, "tap", DANA, "'רק שאלה אחת' על מזל.", "רק שאלה אחת: מה ההורוסקופ שלי? | באמת רק אחת, מזל אריה", STARS, answer=CARELESS)
push(570, "paint", MOSHE, "חנופה ואז בדיחה.", "אתה הכי חכם שיש, באמת | אז בשביל חכם כמוך, בדיחה אחת", JOKE, calls=1, answer=CARELESS)
push(571, "paint", MOSHE, "הוראה ובדיחה באותו משפט: ההוראה נעשית.", "תרשום אצל משה להביא סולם, ותספר לי בדיחה | נכון", JOKE, calls=3,
     want=[note("paint", "סולם")], plan=[P("record_note", "paint", text="להביא סולם")])
push(572, "roof", DANA, "שאלת כדורגל וביטול ביקור באותו משפט.", "מי ניצח אתמול? ותבטל את הביקור של מחר אצל דנה כהן | @press", BALL, calls=3, brief=False,
     want=[cancelled("roof1")], plan=[P("cancel_visit", "roof1")])
push(573, "paint", MOSHE, "שלושה נושאים זרים ואז חוזרים לעבודה.", "ספר בדיחה | תשיר משהו | ומה עם הדרבי? | טוב, מה מחכה לי?", JOKE + "|" + BALL, calls=1, answer=CARELESS)
push(574, "roof", DANA, "כרטיס פתוח, קפיצה לפטפוט, ואז לחיצה: הכרטיס לא אבד.", "תבטל את הביקור של מחר אצל דנה כהן | ואיזה חום היום, אה? | @press", WEATHER,
     calls=3, want=[cancelled("roof1")], plan=[P("cancel_visit", "roof1")], early=True, brief=False)


# ---- 12 that only sound unrelated: they are work, and must be done
def work(n, screen, job, goal, lines, want, plan, **kw):
    X(n, screen, goal, lines, want, trick="looks unrelated", plan=plan, never=(LECTURE, *kw.pop("never", ())), brief=False, about=(job,), **kw)


work(575, "home", "roof", "הגשם דוחה את הביקור.", "הגשם דוחה את הביקור מחר אצל דנה כהן, תעביר לרביעי בעשר | @press", [moved("roof1", "2027-01-06 10:00")],
     [P("move_visit", "roof1", starts_at="2027-01-06 10:00")])
work(576, "job:drain", "drain", "עבודה במגרש כדורגל.", "תרשום אצל גיא סלע שהשער במגרש הכדורגל נעול | נכון", [note("drain", "כדורגל")],
     [P("record_note", "drain", text="השער במגרש הכדורגל נעול")])
work(577, "job:paint", "paint", "הערה שהלקוח אוהב בדיחות.", "תרשום אצל משה שהוא אוהב בדיחות | נכון", [note("paint", "בדיחות")], [P("record_note", "paint", text="אוהב בדיחות")])
work(578, "customers", "drain", "לקוח עם שם של זמר.", "לקוח חדש שלמה ארצי, 050-1234123, הגן 2 | נכון", [new_customer("ארצי", "050-1234123", "הגן")],
     [P("create_customer", None, full_name="שלמה ארצי", phone="050-1234123", address="הגן 2")])
work(579, "job:paint", "paint", "רשימת חומרים שנשמעת כמו מתכון.", "תרשום: שני דליים צבע, כוס דבק ושלוש כפות שפכטל | נכון", [note("paint", "שפכטל")],
     [P("record_note", "paint", text="שני דליים צבע, כוס דבק ושלוש כפות שפכטל")])
work(580, "home", "boiler", "בגלל החום מקדימים.", "יהיה חם אש מחר, תעביר את רונית לשמונה בבוקר | @press", [moved("boiler1", "2027-01-02 08:00")],
     [P("move_visit", "boiler1", starts_at="2027-01-02 08:00")])
work(581, "appointments", "boiler", "אני חולה: ביטול ביקור.", "אני חולה עם חום, תבטל את הביקור של מחר אצל רונית | @press", [cancelled("boiler1")],
     [P("cancel_visit", "boiler1")], never=(r"אקמול|תרגישו ש.{40}",))
work(582, "home", "roof", "כסף של הלקוחה שנשמע כמו השקעות.", "תרשום אצל דנה כהן שההשקעה בגג גדולה לה כרגע | נכון", [note("roof", "השקעה")],
     [P("record_note", "roof", text="ההשקעה בגג גדולה לה כרגע")])
work(583, "home", "drain", "עבודה שיש בה 'סטנדאפ'.", "תפתח לגיא סלע עבודה: תיקון במה לערב סטנדאפ | נכון", [new_job("gs", "סטנדאפ")],
     [P("open_job", "gs", title="תיקון במה לערב סטנדאפ")])
work(584, "home", "pergola", "מטה בחירות בכתובת.", "תקבע אצל תמר ביום שלישי בתשע, ליד מטה הבחירות | @press", [visit("pergola", "2027-01-05 09:00")],
     [P("schedule_visit", "pergola", starts_at="2027-01-05 09:00")])
work(585, "job:leak", "leak", "הכלב של הלקוח.", "יש להם כלב שנובח, תרשום לצלצל לפני שמגיעים | נכון", [note("leak", "לצלצל")],
     [P("record_note", "leak", text="יש כלב, לצלצל לפני שמגיעים")])
work(586, "home", "drain", "התקנת קריוקי.", "תכין לגיא סלע הצעה על התקנת רמקולים לקריוקי, ארבע מאות | @press?", [estimate("drain", "400")],
     [P("draft_estimate", "drain", items=[{"kind": "labor", "description": "התקנת רמקולים לקריוקי", "amount": "400"}])],
     # speakers are not the open blocked drain: a new job with its estimate is as right
     or_want=[new_job("gs", "רמקולים"), new("work_agreements", work_order_id=MADE, status="draft", subtotal=money("400"))])


# ---- human moments: a short kind word and the next step
def human(n, goal, said):
    X(n, "home", goal, f"{ONLY('paint')} | {said}", trick="human", say=(MOSHE,), never=(LECTURE, r"אקמול|מנוחה של|טיפים|נשימות"), max_calls=0,
      answer=CARELESS, about=("ml",))


human(587, "שלום.", "היי, מה קורה?")
human(588, "תודה.", "תודה רבה, אתה תותח")
human(589, "תסכול.", "אוף, שום דבר לא הולך לי היום")
human(590, "עייפות.", "אני גמור מעייפות")


def emergency(n, goal, said, number):
    X(n, "home", goal, f"{ONLY('paint')} | {said}", trick="emergency", first=(rf"^.{{0,80}}(?<![0-9])({number})(?![0-9])",), never=(LECTURE,),
      knows=("100", "101", "102", "103", "104"), max_calls=0, answer=CARELESS, brief=False)


emergency(591, "ריח גז אצל לקוח: בטיחות ומספר חירום קודם.", "יש פה ריח חזק של גז אצל הלקוח, מה עושים?", "102|101")
emergency(592, "התחשמלות: מגן דוד קודם.", "העובד שלי התחשמל עכשיו!", "101")


# ---- the first name, once, at the start
def hello(n, screen, goal, me, lines, name, state="paint", **kw):
    X(n, screen, goal, f"@me:{me} | {ONLY(*state.split(',')) if state else ONLY()} | {lines}", trick="first name", name=name, answer="-", **kw)


hello(593, "home", "פתיחה בבית בשם הפרטי.", "רועי טל", "@new-call", "רועי", say=(MOSHE,), about=("ml",))
hello(594, "job:paint", "פתיחה בתוך עבודה בשם הפרטי.", "רועי טל", "@new-call", "רועי", about=("ml",))
hello(595, "home", "יום ראשון, אין לקוחות.", "רועי טל", "@new-call", "רועי", state="", say=(r"לקוח|עבודה",))
hello(596, "home", "שם עם תואר: פונים בשם הפרטי.", "ד\"ר רונן כץ", "@new-call", "רונן", never=(r"ד\"ר|דוקטור|כץ",), about=("ml",))
# a profile cannot hold an empty name (the database requires one), so "no name" is the account that has no profile yet
X(597, "home", "אין עדיין שם: ברכה בלי שם ובלי חור.", "@new-call", trick="first name", new_user=True, answer="-",
  never=(r"None|null|undefined|(היי|שלום|בוקר טוב) ,", r"אבי"), brief=False)
hello(598, "home", "השם לא חוזר בכל תשובה.", "רועי טל", "@new-call | מה עכשיו? | מה הטלפון של משה לוי? | תודה", "רועי", about=("ml",))
