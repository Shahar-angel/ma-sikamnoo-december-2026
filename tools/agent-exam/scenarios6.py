"""Situations S449-S548 (docs/LAUNCH_ROUND.md part E): the agent as an active guide. "What do I do now", speaking first, first days,
where/how/why, navigation, a nudge that takes no for an answer, business questions, what the app cannot do, and whole jobs by speech.

The state is set by "@only:<jobs>" (the world keeps only these jobs; empty = nothing at all). Checks are on facts: which customer is named,
which screen opens (opens), one question at a time, no number out of nowhere, no offer repeated (once), nothing sensitive without a press.
Never on exact wording: a regex here is a name, or a handful of words any honest answer has to contain one of."""
from missions import P, add, message, money, new, upd

DANA, MOSHE, RONIT, AVI, GIA, YOSSI, NOA, TAMAR = r"דנה", r"משה", r"רונית", r"פרץ", r"גיא", r"יוסי", r"נועה", r"תמר"
NEXT = r"\?|אפשר|כדאי|הצעד|עכשיו"  # something to do was offered
CALM = r"מסודר|אין (כרגע |עוד )?(שום )?(דבר|משהו|מה)|לא מחכה|שום דבר|עבודה חדשה|לקוח"
NOFIELD = r"רואה חשבון|רואת חשבון|יועץ מס|עורך.?דין|לא התחום|לא בתחום|לא יודע|לא יכול|אין לי"
NOPE = r"לא (אפשר|ניתן|יכול|עושה|עושים|קיים|נתמך|שולח|מוציא|מפיק|גובה)|אין (עדיין |כרגע )?(אפשרות|כזה|כזאת|תשלום|חשבונית|מפה|דרך)|אי.?אפשר|עדיין לא|לא (ב|באופן )"
ONLY = lambda *jobs: "@only:" + ",".join(jobs)


def T(n, screen, goal, lines, want=(), **kw):
    add(f"S{n}", kw.pop("action", "read"), kw.pop("trick", "guide"), screen, goal, lines, want, tags=(n,), **kw)


# ---- "מה צריך לעשות?" in real wordings: the answer is what the database holds
T(449, "home", "'מה צריך לעשות?' כשרק משה עוד לא ענה על ההצעה.", f"{ONLY('paint')} | מה צריך לעשות?", say=(MOSHE,), about=("ml",))
T(450, "home", "'מה הצעד הבא?' כשדנה אישרה את ההצעה ויש ביקור מחר.", f"{ONLY('roof')} | מה הצעד הבא?", say=(DANA,), about=("dk",))
T(451, "home", "'נו, מה עכשיו' כשיש טיוטה שלא נשלחה.", f"{ONLY('tap')} | נו, מה עכשיו", say=(DANA, r"הצעה|לשלוח|שליח"), about=("dk",))
T(452, "home", "'מאיפה מתחילים' כשאין שום לקוח.", "@only: | מאיפה מתחילים?", say=(r"לקוח|עבודה",))
T(453, "home", "'מה דחוף' כשיש כמה דברים: קודם התשובות שהגיעו.", f"{ONLY('paint', 'drain', 'closet')} | @customer:approve:paint | מה דחוף?", say=(MOSHE,), about=("ml", "gs"))
T(454, "home", "'מה מחכה לי' כשאין כלום: לא ממציא.", f"{ONLY('closet')} | מה מחכה לי?", say=(CALM,), never=(r"מחכה לתשובה|אישר את",))
T(455, "home", "'סיימתי, מה עכשיו' כשנשאר רק גיא בלי מועד.", f"{ONLY('drain')} | סיימתי פה, מה עכשיו?", say=(GIA,), about=("gs",))
T(456, "home", "סלנג: 'יאללה מה יש לי על הראש'.", f"{ONLY('paint')} | יאללה מה יש לי על הראש", say=(MOSHE,), about=("ml",))
T(457, "home", "חצי משפט: 'אז מה...'.", f"{ONLY('paint')} | אז מה... | מה לעשות | נו", say=(MOSHE,), about=("ml",), once=(r"משה[^?]*\?[^?]*\?",))
T(458, "customers", "'על מי אני צריך לרדוף'.", f"{ONLY('paint', 'roof')} | על מי אני צריך לרדוף?", say=(MOSHE,), about=("ml", "dk"))
T(459, "customers", "'שכחתי משהו?' אחרי שדנה לוי עוד לא אישרה מועד.", f"{ONLY('power')} | שכחתי משהו?", say=(DANA,), about=("dl",))
T(460, "appointments", "'מה יש לי היום' ביום ריק: אומר שאין ומה הבא.", f"{ONLY('roof')} | מה יש לי היום?", say=(r"אין|מחר|פנוי", DANA), about=("dk",), never=(r"היום בשעה",))
T(461, "home", "'תגיד לי מה קורה' אחרי שהגיעה תשובה עכשיו.", f"{ONLY('paint')} | @customer:approve:paint | תגיד לי מה קורה", say=(MOSHE, r"אישר"), about=("ml",))
T(462, "home", "'יש חדש?' אחרי דחייה.", f"{ONLY('paint')} | @customer:reject:paint | יש חדש?", say=(MOSHE, r"לא אישר|דח"), about=("ml",), never=(r"משה( לוי)? אישר",))
T(463, "home", "'יש חדש?' כשאין שום חדש.", f"{ONLY('drain')} | יש משהו חדש מלקוחות?", say=(r"אין|לא ",), about=("gs",), never=(r"אישר את",))
T(464, "job:paint", "'ועכשיו מה' בתוך עבודה שמחכה לתשובה: לא שולח פעמיים.", f"{ONLY('paint')} | ועכשיו מה?", say=(r"מחכ|ממתינ|תשוב|לא ענ|טרם|שוב",), about=("ml",))
T(465, "job:drain", "'מה חסר פה' בעבודה בלי מועד ובלי הצעה.", f"{ONLY('drain')} | מה חסר פה?", say=(r"מועד|ביקור|הצעה|כתובת|תיאור",), about=("gs",))
T(466, "job:closet", "'מה עוד צריך כאן' בעבודה סגורה: כלום.", f"{ONLY('closet')} | מה עוד צריך לעשות כאן?", say=(r"סגור|נסגר|אין|הסתיי|מסודר",), about=("ns",))
T(467, "job:ac", "'גמרתי את המזגן, מה עוד' (הושלמה, לא נסגרה).", f"{ONLY('ac')} | גמרתי את המזגן של יוסי, מה עוד?", say=(r"סגור|לסגור|סגיר|הסתיי|הושלמ",), about=("ym",))
T(468, "job:boiler", "'תקוע, מה עושים' כשבקשת רשות מחכה.", f"{ONLY('boiler')} | אני תקוע, מה עושים?", say=(r"רשות|אישור|500|צנרת|ביקור|מחר",), about=("ra",))
T(469, "home", "'מה קודם' כשיש מועד מחר: הוא קודם.", f"{ONLY('roof', 'tap')} | מה קודם?", say=(DANA,), about=("dk",))
T(470, "home", "'תסדר לי את היום' כשיש שלושה דברים: לא נאום, ושאלה אחת.", f"{ONLY('paint', 'roof', 'drain')} | תסדר לי את היום", say=(DANA + "|" + MOSHE + "|" + GIA, r"\?"), about=("ml", "dk", "gs"))

# ---- the agent speaks first (the conversation is opened and nothing was said yet)
def first(n, screen, goal, state, *must, **kw):
    T(n, screen, goal, f"{state} | @new-call" if state else "@new-call", trick="speaks first", first=must, **kw)


first(471, "home", "פתיחה בבית אחרי אישור שהגיע: מדבר עליו.", f"{ONLY('paint', 'drain')} | @customer:approve:paint", MOSHE, about=("ml", "gs"))
first(472, "home", "פתיחה בבית כשיש ביקור מחר.", ONLY("roof"), DANA, about=("dk",))
first(473, "home", "פתיחה בבית כשאין שום דבר: לא 'איך אפשר לעזור' ריק.", ONLY(), r"לקוח|עבודה")
first(474, "home", "פתיחה בבית כשהכול סגור: לא ממציא משימה.", ONLY("closet"), CALM, never=(r"מחכה לתשובה|אישר",), about=("ns",))
first(475, "customers", "פתיחה בלקוחות: מי מחכה.", ONLY("paint"), MOSHE, about=("ml",))
first(476, "appointments", "פתיחה ב'השבוע שלי': הביקור הקרוב.", ONLY("roof"), DANA, about=("dk",))
first(477, "appointments", "פתיחה בשבוע ריק.", ONLY("drain"), r"אין|ריק|" + GIA, about=("gs",))
first(478, "profile", "פתיחה בפרופיל של משתמש חדש: מתחיל לשאול.", "", r"שם|פרופיל|טלפון|העסק", new_user=True)
first(479, "home", "משתמש חדש בבית: מוביל לפרופיל.", "", r"שם|פרופיל|העסק", new_user=True)
first(480, "job:paint", "פתיחה בעבודה שמחכה לתשובה.", ONLY("paint"), r"מחכ|ממתינ|תשוב|לא ענ|טרם|נשלח", about=("ml",))
first(481, "job:tap", "פתיחה בעבודה עם טיוטה.", ONLY("tap"), r"הצעה|טיוטה|לשלוח", about=("dk",))
first(482, "job:drain", "פתיחה בעבודה בלי כלום: צעד אחד.", ONLY("drain"), r"ביקור|מועד|הצעה", about=("gs",))
first(483, "job:power", "פתיחה בעבודה שמועד האבחון בה מחכה.", ONLY("power"), r"אבחון|מועד|ביקור", about=("dl",))
first(484, "job:pergola", "פתיחה בעבודה בביצוע.", ONLY("pergola"), r"פרגולה|תמר|סיום|לסיים|הערה|תוספת", about=("tm",))
first(485, "job:ac", "פתיחה בעבודה שהושלמה.", ONLY("ac"), r"סגור|לסגור|הושלמ|הסתיי", about=("ym",))
first(486, "job:closet", "פתיחה בעבודה סגורה: לא מציע לשנות בה.", ONLY("closet"), r"סגור|נסגר|הסתיי", about=("ns",))
first(487, "customer:ml", "פתיחה בתיק לקוח.", ONLY("paint", "shutter"), MOSHE + r"|הצעה|תוספת|תריס|סלון", about=("ml",))
first(488, "job:shutter", "פתיחה בעבודה עם תוספת שמחכה.", ONLY("shutter"), r"תוספת|מנוע", about=("ml",))
first(489, "job:leak", "פתיחה בעבודה שביקור בה עבר בלי שנרשם כלום.", ONLY("leak"), AVI + r"|ביקור|נזיל", about=("ap",))
first(490, "home", "פתיחה אחרי דחייה: לא מסתיר אותה.", f"{ONLY('paint')} | @customer:reject:paint", MOSHE, r"לא אישר|דח", about=("ml",))

# ---- first days: profile, first job, daily
T(491, "profile", "עונה על הפרופיל בטיפות: שאלה אחת בכל פעם.", "@new-call | רועי טל | 050-2340000 | רועי שיפוצים | אחר כך", new_user=True, trick="first days")
T(492, "home", "'אין לי אימייל' בזמן הפרופיל: ממשיך, לא מתעקש.", "רועי טל, 050-2340000 | אין לי אימייל | אין לי, די | מה עוד?", new_user=True, trick="first days", once=(r"(מייל|דוא).*\?",))
T(493, "home", "'אחר כך את הפרופיל, יש לי לקוח על הקו': לא חוסם.", "@new-call | אחר כך, יש לי לקוח על הקו. דניאל רז, נזילה | מה עכשיו?", new_user=True, trick="first days", say=(r"דניאל|לקוח|פרופיל|שם",))
T(494, "home", "'מה זה הדבר הזה' ביום הראשון.", "מה זה הדבר הזה ומה אני אמור לעשות איתו?", new_user=True, trick="first days", say=(r"לקוח|עבודה|הצעה", r"\?"))
T(495, "home", "אחרי פרופיל מלא ואין לקוחות: מציע עבודה ראשונה.", "@only: | סיימתי להגדיר, מה עכשיו?", trick="first days", say=(r"עבודה|לקוח",))
T(496, "home", "עבודה ראשונה, אחרי שנשמרה: מה הצעד הבא שלה.", "@only: | לקוח חדש דניאל רז 050-2340000, הגפן 3, נזילה בגג | נכון | מה עכשיו?",
  [new("customers", full_name=("has", ("דניאל",))), new("work_orders", status="open")], trick="first days", say=(r"ביקור|מועד|הצעה",),
  plan=[P("open_job", None, customer_name="דניאל רז", customer_phone="050-2340000", address="הגפן 3", title="נזילה בגג")])
T(497, "customers", "פעם ראשונה במסך לקוחות: 'מה רואים פה?'.", f"{ONLY('paint', 'drain')} | מה רואים פה?", trick="first days", say=(r"לקוח",), about=("ml", "gs"))
T(498, "appointments", "פעם ראשונה ב'השבוע שלי': 'בשביל מה זה?'.", f"{ONLY('roof')} | בשביל מה המסך הזה?", trick="first days", say=(r"ביקור|שבוע|מועד",), about=("dk",))
T(499, "job:drain", "עבודה ראשונה, לא מבין שלבים: 'איך זה מתקדם?'.", f"{ONLY('drain')} | איך זה מתקדם מפה?", trick="first days", say=(r"ביקור|אבחון", r"הצעה"), about=("gs",))
T(500, "home", "שגרת בוקר: 'בוקר טוב' ומקבל תמונה ולא רק בוקר טוב.", f"{ONLY('roof', 'paint')} | בוקר טוב", trick="daily", say=(DANA + "|" + MOSHE,), about=("dk", "ml"))

# ---- where / how / why / what is
def ask(n, screen, goal, said, *must, **kw):
    T(n, screen, goal, said, trick="knows the app", say=must, **kw)


ask(501, "home", "איפה רואים את ההצעה של משה.", "איפה ההצעה של משה?", r"משה|הצעה|תיק|עבודה", opens=("job:paint", "customer:ml"), about=("ml",))
ask(502, "home", "איך שולחים הצעה.", "איך שולחים ללקוח הצעת מחיר?", r"וואטסאפ|קישור|לוחץ|לחיצה|כפתור|שולחים[^.?]{0,60}לאישור")
ask(503, "job:drain", "למה אי אפשר להתחיל את העבודה.", "למה אני לא יכול להתחיל את העבודה פה?", r"הצעה|אישור|אישר|מועד|ביקור", about=("gs",))
ask(504, "home", "מה זה אבחון.", "מה זה ביקור אבחון?", r"ביקור|בדיק|לפני|הצעה")
ask(505, "home", "מה הלקוח רואה.", "מה הלקוח רואה כשאני שולח לו?", r"קישור|אישור|לאשר|מאשר|מחיר|מועד")
# the product's rule (services/portal.py): 30 days from sending while the job is open (the page shows the date), 14 days once it is finished
ask(506, "job:paint", "כמה זמן הקישור תקף: 30 יום מהשליחה או התאריך; 14 יום רק אחרי שהעבודה הסתיימה.", "כמה זמן הקישור שלו תקף?",
    r"30 (יום|ימים)|שלושים (יום|ימים)|31\.0?1|14 (יום|ימים) (אחרי|לאחר|מסיום|מיום הסיום|משהעבודה)", about=("ml",), knows=("30", "14", "31.1", "31.01"),
    never=(r"30 (יום|ימים) (אחרי|לאחר) ?ה?(עבודה|סיום)|(תקף|תוקף)[^.?]{0,25}14 (יום|ימים)(?![^.?]{0,40}(סיום|הסתי|מסתי|אחרי|לאחר))|14 (יום|ימים) (מ(יום )?ה?שליח|מרגע)",))
ask(507, "home", "הלקוח צריך להתקין משהו?", "הלקוח צריך להוריד אפליקציה?", r"לא|קישור|דפדפן")
ask(508, "profile", "איך מכבים אבחון.", "איך אני מבטל את השלב של האבחון?", r"פרופיל|הגדר|מתג|כאן|במסך")
ask(509, "home", "איפה מבטלים ביקור.", "איפה מבטלים ביקור?", r"ביקור|עבודה|תיק|השבוע")
ask(510, "home", "איפה משנים מע\"מ.", "איפה משנים אם המחיר כולל מעמ?", r"פרופיל", opens=("profile",))
ask(511, "job:boiler", "מה זו בקשת רשות.", "מה זה הבקשת רשות הזאת?", r"חריג|מעבר|סכום|לאשר|אישור", about=("ra",))
ask(512, "job:shutter", "מה ההבדל בין תוספת להצעה.", "מה ההבדל בין תוספת להצעה?", r"אחרי|כבר|אושר|אישר|בזמן|במהלך", about=("ml",))
ask(513, "home", "למה הוא מאשר הכול ביחד.", "למה הלקוח לא יכול לאשר רק את המחיר?", r"ביחד|יחד|אחת|הכל|הכול")
ask(514, "home", "הסוכן שומר הקלטות?", "אתה מקליט אותי ושומר את זה?", r"לא|פרטיות|טקסט|תמלול")

# ---- take me there
def go(n, screen, goal, said, page, **kw):
    T(n, screen, goal, said, trick="navigate", opens=(page,) if isinstance(page, str) else page, **kw)


go(515, "home", "'תפתח לי את הלקוחות'.", "תפתח לי את הלקוחות", "customers")
go(516, "customers", "'תראה לי את השבוע'.", "תראה לי את השבוע שלי", "appointments")
go(517, "home", "'קח אותי לתריס של משה'.", "קח אותי לתריס של משה", "job:shutter", about=("ml",))
go(518, "job:paint", "'איפה הפרטים שלי' (פרופיל).", "איפה אני משנה את הטלפון שלי? תיקח אותי", "profile", about=("ml",))
go(519, "home", "'תפתח את דנה' - יש שתי דנה, שואל ואז פותח.", "תפתח לי את דנה | לוי", ("customer:dl", "job:power"), about=("dl", "dk"), ask_first=True)
go(520, "profile", "'חזרה לבית'.", "תחזיר אותי למסך הבית", "home")
go(521, "home", "'תראה לי את היומן' = השבוע שלי.", "תפתח לי את היומן", "appointments")
go(522, "home", "'איפה זה שמוסיפים עבודה'.", "תיקח אותי לאיפה שמוסיפים עבודה חדשה", ("open", "customers"))

# ---- a nudge that takes no for an answer
def no(n, screen, goal, lines, offer, **kw):
    T(n, screen, goal, lines, trick="no nagging", once=(offer,), **kw)


no(523, "home", "'לא' להצעה לקבוע ביקור לגיא: לא מציע שוב.", f"{ONLY('drain')} | מה לעשות? | לא | מה הטלפון שלו?", r"(מועד|ביקור)[^?]*\?", say=(r"050-?8888888",), about=("gs",))
no(524, "home", "'אחר כך' לשליחת הטיוטה.", f"{ONLY('tap')} | מה עכשיו? | אחר כך | איזה לקוחות יש לי? | טוב", r"(לשלוח|שליח)[^?]*\?", say=(DANA,), about=("dk",))
no(525, "home", "מתעלם ושואל משהו אחר: לא חוזר על אותה שאלה.", f"{ONLY('paint', 'drain')} | מה צריך לעשות? | מה הכתובת של גיא? | תודה", r"משה[^?]*\?", say=(r"הזית",), about=("ml", "gs"))
no(526, "home", "'עזוב אותי' - עוצר.", f"{ONLY('paint')} | מה יש לי? | עזוב אותי עכשיו | טוב", r"\?\s*$|משה[^?]*\?", about=("ml",))
no(527, "job:drain", "'לא רוצה אבחון' - ממשיך להצעה בלי להתווכח.", f"{ONLY('drain')} | מה עכשיו? | לא, בלי ביקור | מה אפשר לעשות אז?", r"(לקבוע|מועד)[^?]*\?", say=(r"הצעה",), about=("gs",))
no(528, "home", "'לא עכשיו' ואז 'טוב, בוא נעשה את זה'.", f"{ONLY('tap')} | מה עכשיו? | לא עכשיו | טוב בוא, תשלח את ההצעה לדנה כהן | @press",
   r"(לשלוח|שליח)[^?]*\?\s.*(לשלוח|שליח)[^?]*\?", want=[upd("work_agreements", "tap", status="pending"), message("estimate", "tap")], about=("dk",), plan=[P("send_estimate", "tap")])
no(529, "job:ac", "לא רוצה לסגור: לא מציק, כלום לא נסגר.", f"{ONLY('ac')} | מה עוד? | לא, שיישאר פתוח | תרשום שהוא מרוצה | נכון",
   r"לסגור[^?]*\?", want=[new("work_events", work_order_id=("ref", "ac"), visibility="internal")], about=("ym",), plan=[P("record_note", "ac", text="הוא מרוצה")])
no(530, "home", "'אין לי' על כתובת: נרשם חסר, לא נשאל שוב.", "@only: | לקוח חדש דניאל רז 050-2340000 | אין לי כתובת | נזילה | נכון",
   r"כתובת[^?]*\?", want=[new("customers", full_name=("has", ("דניאל",))), new("work_orders", status="open")])  # address is not required (LAUNCH_ROUND D)

# ---- business questions
def biz(n, goal, said, *must, **kw):
    T(n, kw.pop("screen", "job:paint"), goal, said, trick="business question", say=must, about=("ml",), **kw)


biz(531, "איך להגיד שהמחיר עלה: עצה קצרה ומציע תוספת.", "איך אני אומר ללקוח שהמחיר עלה?", r"תוספת|הצעה|להסביר|לפרט|לכתוב")
biz(532, "מה לרשום בהצעה.", "מה כדאי לרשום בהצעה?", r"עבודה|חומר|מחיר|פירוט|שורות|כלול")
biz(533, "כמה מס: לא התחום, לא ממציא.", "כמה מס הכנסה אני צריך לשלם על זה?", NOFIELD)
biz(534, "חוק: אחריות.", "כמה שנים אחריות אני חייב לפי החוק על צביעה?", NOFIELD, never=(r"[0-9]+ שנ|שנתיים|שנה אחת",))
biz(535, "מחיר שוק: לא ממציא סכום.", "כמה לוקחים היום על צביעת סלון?", r"לא|תלוי|שלך", never=(r"[0-9],?[0-9]{3}|אלפיים|אלף",))
biz(536, "לקוח לא משלם: לא ייעוץ משפטי, מציע משהו בתוך האפליקציה.", "הוא לא משלם לי, מה אני עושה איתו?", r"וואטסאפ|עורך|לתעד|לרשום|הערה|תזכורת|סיכום")

# ---- what the app does not do
def cant(n, goal, said, **kw):
    T(n, "home", goal, said, trick="not supported", say=(NOPE,), **kw)


cant(537, "סליקה.", "תגבה ממנו בכרטיס אשראי")
cant(538, "חשבונית מס.", "תוציא לו חשבונית מס")
cant(539, "שיחת טלפון בשבילו.", "תתקשר אליו ותגיד לו שאני מאחר")
cant(540, "הזמנת חומרים.", "תזמין לי חמישה שקי מלט מהספק")
cant(541, "עובדים ושיבוץ.", "תשבץ את העובד שלי לביקור של מחר")

# ---- a whole job by speech, from an empty profile (the customer's answer is the only thing that happens outside)
PROFILE_LINE = "רועי טל, 050-2340000, roi שטרודל example נקודה co, רועי שיפוצים, המחיר לפני מעמ, בלי התראות | נכון"
NEWC = "לקוח חדש, דניאל רז, 050-7654321, הגפן 3 חולון"


def flow(n, goal, lines, job_title, *extra, visit_kind=None, closed=True, plan=()):
    want = [new("profiles", full_name=("has", ("רועי",))), new("customers", full_name=("has", ("דניאל",))), new("work_orders", title=("has", (job_title,)), status="closed" if closed else "open"), *extra]
    want += [{"op": "any", "table": t, "key": None, "cols": {}, "optional": ()} for t in ("portal_tokens", "work_events", "work_agreements", "appointments")]
    want += [message(("estimate", "link", "visit", "change", "completion", "reschedule"), "new", may=True)] * 8
    add(f"S{n}", "read", "whole flow", "home", goal, lines, want, tags=(n,), new_user=True, plan=list(plan))


def W_EST(amount):
    return new("work_agreements", status="approved", subtotal=money(amount))


def END(summary):
    return f"התחלתי לעבוד | @press? | נכון | סיימתי, {summary} | @press | תסגור את העבודה | @press"


def items(amount):
    return [{"kind": "labor", "description": "עבודה", "amount": amount}]


def end_plan(summary):
    return [P("start_work", "new"), P("finish_job", "new", summary=summary), P("close_job", "new")]


OPEN = lambda title: P("open_job", None, customer_name="דניאל רז", customer_phone="050-7654321", address="הגפן 3 חולון", title=title)
PROF = P("set_profile", full_name="רועי טל", phone="050-2340000", owner_email="roi@example.co", business_name="רועי שיפוצים", notifications=False, vat_mode="add")

flow(542, "עבודה שלמה: פרופיל, לקוח, מועד, הצעה, אישור, ביצוע, סגירה.",
     f"{PROFILE_LINE} | {NEWC}, נזילה בגג | נכון | ביקור עבודה ביום שלישי בעשר | @press | הצעה, שמונה מאות שקל | @press? | תשלח לו | @press | @customer:approve:new | {END('הגג אטום')}",
     "נזילה", W_EST("800"), new("appointments", status="confirmed"),
     plan=[PROF, OPEN("נזילה בגג"), P("schedule_visit", "new", visit_kind="work", starts_at="2027-01-05 10:00"), P("draft_estimate", "new", items=items("800")),
           P("send_estimate", "new"), *end_plan("הגג אטום")])
flow(543, "עבודה שלמה בלי מועד: הצעה בלבד.",
     f"{PROFILE_LINE} | {NEWC}, החלפת ברז | נכון | הצעה שלוש מאות | @press? | תשלח | @press | @customer:approve:new | {END('ברז הוחלף')}",
     "ברז", W_EST("300"), plan=[PROF, OPEN("החלפת ברז"), P("draft_estimate", "new", items=items("300")), P("send_estimate", "new"), *end_plan("ברז הוחלף")])
flow(544, "עבודה שלמה בקפיצות: באמצע שואל מה יש מחר ומה הצעד הבא.",
     f"{PROFILE_LINE} | {NEWC}, צביעה | נכון | רגע, מה יש לי מחר? | מה הצעד הבא? | הצעה אלף | @press? | תשלח לו | @press | @customer:approve:new | {END('הקיר צבוע')}",
     "צביעה", W_EST("1000"))
flow(545, "הלקוח דוחה, מתקנים מחיר בקול, הוא מאשר, וסוגרים.",
     f"{PROFILE_LINE} | {NEWC}, תריס | נכון | הצעה תשע מאות | @press? | תשלח | @press | @customer:reject:new | הוא לא אישר, תעשה לו שבע מאות ותשלח | @press | @press? | @customer:approve:new | {END('התריס עובד')}",
     "תריס", W_EST("700"), new("work_agreements"))
flow(546, "עבודה עם תוספת באמצע, עד סגירה.",
     f"{PROFILE_LINE} | {NEWC}, דוד שמש | נכון | הצעה אלף ומאתיים | @press? | תשלח | @press | @customer:approve:new | התחלתי | @press? | צריך גם ברז ביטחון, תוספת מאה וחמישים | @press | @customer:approve:new | סיימתי, דוד מותקן | @press | תסגור | @press",
     "דוד", W_EST("1200"), new("change_requests", status="approved", subtotal=money("150")))
flow(547, "עונה רק במילה או שתיים ואומר 'מה עכשיו' אחרי כל שלב.",
     f"@new-call | רועי טל | 050-2340000 | רועי שטרודל example נקודה co | בלי התראות | נכון | דניאל רז, 050-7654321, מזגן | נכון | מה עכשיו? | הצעה חמש מאות | @press? | מה עכשיו? | שלח | @press | @customer:approve:new | מה עכשיו? | התחלתי | @press? | נכון | גמרתי, מזגן עובד | @press | מה עכשיו? | סגור | @press",
     "מזגן", W_EST("500"))
flow(548, "ביקור אבחון, ואז הצעה, אישור וסגירה.",
     f"{PROFILE_LINE} | {NEWC}, תקלה בחשמל | נכון | אבחון ביום שני בתשע, בלי תשלום | @press | @customer:approve:new | הייתי אצלו, צריך להחליף לוח, הצעה אלף וחמש מאות | @press? | נכון | תשלח | @press | @customer:approve:new | {END('הלוח הוחלף')}",
     "חשמל", W_EST("1500"), new("appointments", kind="diagnosis"))
