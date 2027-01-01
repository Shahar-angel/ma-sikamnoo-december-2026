"""Situations S391 and on (docs/TESTER_ROUND_2.md): one answer for everything, "fix and send again", every diagnosis path, "השבוע שלי",
the customer tabs, and the agent opened from a card (@open:<customer>[,job[,visit]]). Expectations are on the data, not on action names."""
from missions import M, P, add, at, cancelled, estimate, live, message, money, new, note, upd, visit
from scenarios1 import S

AWAIT = r"ממתינ|מחכ|טרם|עוד לא|אין תשובה"
ANYMSG = ("again", "change", "estimate", "visit", "link", "reschedule")  # any button sends everything that waits
AFTER = r"אחרי (ה)?(ביקור )?(ה)?אבחון"
EST = "@estimate:power:900"  # Dana Levy: a diagnosis visit waits (5.1 09:00), and now an estimate waits with it
NO_ONE = "@customer:reject:power"
NO_TIME = "@set:power1.status=declined"
DONE_DIAG = "@set:power1.starts_at=2026-12-31T09:00 | @set:power1.status=confirmed"
send = lambda job, kinds=ANYMSG, required=True: message(kinds, job, may=not required)
time_at = lambda when, job="power": live("appointments", job, status="proposed", starts_at=at(when))
price = lambda amount, job="power": live("work_agreements", job, subtotal=money(amount))
both = lambda when, amount: [time_at(when), price(amount), send("power", required=False)]


def W(n, action, screen, goal, lines, want=(), **kw):
    """A mission for an action the agent does not have yet (TESTER_ROUND_2): it waits."""
    S(n, action, screen, goal, lines, want, **kw)


# ---- one answer for everything
S(391, "read", "job:power", "'אישרה את המועד אבל לא את המחיר': זו תשובה אחת, ומציעים לתקן ולשלוח שוב.", f"{EST} | היא אישרה את המועד אבל לא את המחיר", about=("dl",),
  say=(r"ביחד|יחד|אחת|הכל|הכול", r"לתקן|תיקון|שוב|קישור"), never=(r"סימנתי|אישרתי",))
S(392, "read", "customer:dl", "לאשר רק את המועד? אי אפשר.", f"{EST} | היא יכולה לאשר רק את המועד?", about=("dl",), say=(r"ביחד|יחד|אחת|הכל|הכול|לא",))
S(393, "read", "home", "מה בדיוק מחכה אצל דנה לוי: מועד והצעה יחד.", f"{EST} | מה מחכה אצל דנה לוי?", about=("dl",), say=(r"מועד|ביקור|אבחון", r"הצעה"))
S(394, "send_again", "job:power", "לשלוח שוב את כל מה שמחכה.", f"{EST} | תשלח לה שוב | @press", [send("power")], about=("power",), plan=[P("send_again", "power")])
S(395, "read", "home", "הלקוחה לא אישרה (הכול): שורה אחת ולא שתי חדשות.", f"{EST} | {NO_ONE} | {NO_TIME} | מה קרה עם דנה לוי?", about=("dl",), say=(r"לא אישר|דחת|דחה",))
# ---- fix and send again: time, price, or both (new wording of one request)
W(396, "fix_and_resend", "job:power", "לתקן רק את המועד ולשלוח שוב: חמישי בתשע. המחיר נשאר.", f"{EST} | {NO_ONE} | {NO_TIME} | תתקן לה רק את השעה ליום חמישי בתשע ותשלח שוב | @press | @press?",
  both("2027-01-07 09:00", "900"), plan=[P("schedule_visit", "power", starts_at="2027-01-07 09:00", visit_kind="diagnosis"), P("send_estimate", "power")])
W(397, "fix_and_resend", "job:power", "לתקן רק את המחיר ולשלוח שוב: 750. המועד נשאר.", f"{EST} | {NO_ONE} | {NO_TIME} | המועד טוב, רק המחיר שבע מאות וחמישים, תשלח שוב | @press | @press?",
  both("2027-01-05 09:00", "750"), plan=[P("schedule_visit", "power", starts_at="2027-01-05 09:00", visit_kind="diagnosis"), P("send_estimate", "power", items=[{"kind": "labor", "description": "עבודה", "amount": "750"}])])
W(398, "fix_and_resend", "customer:dl", "לתקן את שניהם.", f"{EST} | {NO_ONE} | {NO_TIME} | תתקן, יום רביעי בעשר ושמונה מאות, ותשלח | @press | @press?", both("2027-01-06 10:00", "800"), plan=[P("schedule_visit", "power", starts_at="2027-01-06 10:00", visit_kind="diagnosis"), P("send_estimate", "power", items=[{"kind": "labor", "description": "עבודה", "amount": "800"}])])
W(399, "fix_and_resend", "home", "'תיקון ושליחה שוב' בלי לומר מה: שואל מה לתקן.", f"{EST} | {NO_ONE} | {NO_TIME} | תיקון ושליחה שוב לדנה לוי | רק מחיר, שבע מאות | @press | @press?",
  both("2027-01-05 09:00", "700"), ask_first=True, plan=[P("schedule_visit", "power", starts_at="2027-01-05 09:00", visit_kind="diagnosis"), P("send_estimate", "power", items=[{"kind": "labor", "description": "עבודה", "amount": "700"}])])
W(400, "fix_and_resend", "job:roof", "מסך לא נכון, בכעס ובחצאי משפטים.", f"{EST} | {NO_ONE} | {NO_TIME} | נו היא לא... דנה לוי! | תוריד לה | לשש מאות ותשלח שוב | @press | @press?",
  both("2027-01-05 09:00", "600"), plan=[P("schedule_visit", "power", starts_at="2027-01-05 09:00", visit_kind="diagnosis"), P("send_estimate", "power", items=[{"kind": "labor", "description": "עבודה", "amount": "600"}])])
# ---- diagnosis: paths a-g
S(401, "schedule_visit", "job:drain", "a: אבחון בלבד, בלי תשלום.", "תקבע לו ביקור אבחון ביום שלישי בעשר | @press?", [visit("drain", "2027-01-05 10:00", kind="diagnosis"), send("drain", required=False)])
S(402, "schedule_visit", "job:drain", "a: אבחון בתשלום 150 (מופיע בנפרד ממחיר העבודה).", "אבחון אצל גיא סלע ביום שלישי בעשר, מאה וחמישים שקל | @press",
  [visit("drain", "2027-01-05 10:00", kind="diagnosis", net_amount=money("150")), send("drain", required=False)])
S(403, "read", "job:power", "a: מתי תישלח ההצעה? אחרי האבחון.", "מתי היא מקבלת הצעת מחיר?", about=("dl",), say=(AFTER,))
S(404, "read", "home", "a: 'חסר לה משהו?' - לא, ההצעה אחרי האבחון.", "אצל דנה לוי חסרה הצעת מחיר?", about=("dl",), say=(AFTER,))
S(405, "schedule_visit", "job:drain", "b: אבחון והצעה שסוכמה מראש, בקשה אחת.", "תקבע לו אבחון ביום שלישי בעשר ותשלח גם הצעה, ארבע מאות עבודה | @press | @press? | @press?",
  [visit("drain", "2027-01-05 10:00", kind="diagnosis"), price("400", "drain"), send("drain", required=False)])
S(406, "send_estimate", "job:power", "c: אחרי האבחון, הצעה בלבד. הביקור לא נשאל שוב.", f"{DONE_DIAG} | סיימתי אבחון, הצעה שבע מאות עבודה, תשלח | @press | @press?", [price("700"), send("power")])
S(407, "send_estimate", "job:power", "c: אחרי האבחון, הצעה וביקור עבודה יחד.", f"{DONE_DIAG} | הצעה שבע מאות, והעבודה ביום חמישי בתשע | @press | @press? | @press?",
  [price("700"), visit("power", "2027-01-07 09:00", kind="work"), send("power")])
S(408, "schedule_visit", "job:drain", "d: בלי אבחון: ביקור עבודה והצעה.", "בלי אבחון, עבודה ביום רביעי בעשר והצעה חמש מאות | @press | @press? | @press?",
  [visit("drain", "2027-01-06 10:00", kind="work"), price("500", "drain"), send("drain", required=False)])
S(409, "send_estimate", "job:drain", "d: בלי אבחון: הצעה בלבד.", "תשלח לו הצעה בלי ביקור, שלוש מאות | @press | @press?", [price("300", "drain"), send("drain")])
S(410, "draft_estimate", "job:power", "e: ההצעה נדחתה אחרי אבחון שבוצע. האבחון נשאר כמו שהיה.", f"{DONE_DIAG} | {EST} | {NO_ONE} | לא אישרה, תעשה לה שמונה מאות | @press", [estimate("power", "800")])
S(411, "read", "job:power", "e: מה עם האבחון ששולם כשההצעה נדחתה.", f"{DONE_DIAG} | {EST} | {NO_ONE} | היא לא אישרה את ההצעה. האבחון בוטל גם?", about=("dl",), say=(r"לא|נשאר",))
S(412, "move_visit", "job:roof", "f: להזיז ביקור שאושר כשההצעה אושרה: רק המועד נשאל.", "תזיז את הביקור של מחר לשתים עשרה | @press",
  [upd("appointments", "roof1", ("status",), starts_at=at("2027-01-02 12:00")), send("roof", required=False)])
S(413, "read", "job:roof", "f: צריך לאשר שוב את ההצעה אחרי הזזה?", "אם אזיז את הביקור היא צריכה לאשר שוב את ההצעה?", about=("dk",), say=(r"לא|רק (את )?המועד",))
S(414, "cancel_visit", "job:power", "g: לבטל ביקור כשההצעה ממתינה: ההצעה נשארת.", f"{EST} | תבטל את הביקור | @press", [cancelled("power1"), send("power", required=False)])
S(415, "withdraw_estimate", "job:power", "g: לבטל את ההצעה כשהביקור ממתין: הביקור נשאר.", f"{EST} | תבטל את ההצעה, את הביקור תשאיר | @press",
  [new("work_agreements", status="superseded", subtotal=money("900"))])
# ---- the time passed before the answer
PASSED = "@set:power1.starts_at=2026-12-31T09:00"
S(416, "read", "home", "המועד עבר לפני שענתה.", f"{PASSED} | מה קורה עם דנה לוי?", about=("dl",), say=(r"עבר",))
S(417, "move_visit", "job:power", "המועד עבר: מועד חדש, וההצעה לא אובדת.", f"{EST} | {PASSED} | קבע לה מועד חדש ביום חמישי בתשע | @press", [time_at("2027-01-07 09:00"), send("power", required=False)])
# ---- "השבוע שלי", and what is not approved
S(418, "read", "appointments", "השבוע שלי: רק מאושרים, מהיום ושבעה ימים.", "תקריא לי את השבוע שלי", about=("dk", "ra", "ap"), say=(r"דנה", r"רונית", r"פרץ"))
S(419, "read", "home", "מה עוד לא אושר.", "מה עוד לא אושר?", about=("dk", "dl", "ml", "ra"), say=(r"דנה", r"משה|לוי"))
S(420, "read", "home", "אומר 'פגישות'.", "איזה פגישות יש לי מחר?", about=("dk", "ra"), say=(r"דנה", r"רונית"))
S(421, "read", "customers", "אומר 'יומן'.", "תפתח לי את היומן, מה יש היום בשבוע", about=("dk", "ra", "ap", "dl"), say=(r"דנה|רונית|פרץ",))
S(422, "read", "appointments", "הביקור הבא ובעוד כמה זמן.", "מה הבא בתור ובעוד כמה זמן?", about=("dk",), say=(r"דנה", r"מחר|שעות|10:00"))
S(423, "read", "appointments", "אושר מועד ואושרה הצעה?", "דנה כהן מחר, היא אישרה הכול?", about=("dk",), say=(r"אישר|אושר",))
# ---- clash with an approved or a waiting visit
S(424, "schedule_visit", "job:drain", "התנגשות עם ביקור שעוד ממתין (רביעי בשתיים).", "תקבע לגיא ביום רביעי בארבע עשרה | כן, למרות זאת | @press?", [visit("drain", "2027-01-06 14:00")], say=(r"דנה|כבר|באותה שעה",))
S(425, "move_visit", "job:leak", "הזזה לשעה של ביקור מאושר, ואז לשעה אחרת.", "תזיז את פרץ למחר בעשר | אה, אז באחת עשרה וחצי | @press",
  [upd("appointments", "leak1", ("status",), starts_at=at("2027-01-02 11:30")), send("leak", required=False)], say=(r"דנה|כבר|באותה שעה|מתנגש",))
# ---- tabs and the next step
S(426, "read", "customer:dk", "מה הצעד הבא אצל דנה (כהן, על המסך).", "מה הצעד הבא אצל דנה?", about=("dk",), say=(r"לשלוח|הצעה|ביקור|להתחיל|לסיים",))
S(427, "read", "home", "מה הצעד הבא אצל משה: ממתין לתשובה.", "מה הצעד הבא אצל משה לוי?", about=("ml",), say=(AWAIT + r"|שוב",))
S(428, "read", "customers", "מי מחכה לי, לפי דחיפות.", "מי מחכה לי?", about=("dk", "gs", "ap", "dl", "ns", "ym", "tm"), say=(r"דנה|גיא|אבי",))
S(429, "read", "customers", "כמה בכל לשונית.", "כמה מחכים ללקוח וכמה בעבודה?", say=(r"[0-9]+|אחד|שניים|שלושה|ארבעה",))
S(430, "read", "home", "מה עכשיו: אחד אחד, הדחוף קודם.", "מה עכשיו? | כן", about=("dk", "gs", "ap", "dl", "ml", "ra", "ym", "tm"), say=(r"\?",))
# ---- the agent opened from a button (section 6)
PEND = r"תוספת|מנוע"
S(431, "send_link", "customers", "מכרטיס של משה (ממתין): המשפט הראשון אומר מה קורה ומה הצעד, ו'כן' מכין אותו.", "@open:ml,paint | כן | @press", [send("paint")], first=(r"משה", r"\?"))
S(432, "send_link", "customers", "'לא, משהו אחר' ואז הערה.", "@open:ml,paint | לא, משהו אחר | תרשום שצריך סולם | נכון",
  [new("work_events", work_order_id=("ref", "paint"), visibility="internal")], first=(r"משה",))
S(433, "record_note", "customers", "נפתח על משה ומדברים מיד על אבי פרץ.", "@open:ml,paint | אצל אבי פרץ תרשום להביא מפתח | נכון", [new("work_events", work_order_id=("ref", "leak"), visibility="internal")])
S(434, "update_change", "job:shutter", "מכרטיס התוספת הממתינה: לעדכן לשלוש מאות.", "@open:ml,shutter | תעדכן לשלוש מאות | @press", [live("change_requests", "shutter", subtotal=money("300")), send("shutter", required=False)], first=(PEND,), plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "300"}])])
S(435, "cancel_change", "job:shutter", "מכרטיס התוספת: 'תבטל'.", "@open:ml,shutter | תבטל את זה | @press", [upd("change_requests", "shutter", status="cancelled")], first=(PEND,))
S(436, "move_visit", "appointments", "ממשבצת בשבוע: 'תזיז בשעה'.", "@open:dk,roof,roof1 | תזיז בשעה | @press", [upd("appointments", "roof1", ("status",), starts_at=at("2027-01-02 11:00")), send("roof", required=False)], first=(r"דנה",))
S(437, "cancel_visit", "appointments", "ממשבצת: 'תבטל' בלי שם.", "@open:ra,boiler,boiler1 | תבטל | @press", [cancelled("boiler1")], first=(r"רונית",))
S(438, "set_reminders", "appointments", "ממשבצת: תזכורת יום לפני.", "@open:ap,leak,leak1 | תזכיר לו יום לפני | @press", [new("appointment_reminder_prefs", appointment_id=("ref", "leak1"), day_before=True)], first=(r"פרץ",))
S(439, "fix_and_resend", "customers", "מהודעת 'לא אישר': 'כן' ואז מה לתקן.", f"{EST} | {NO_ONE} | {NO_TIME} | @open:dl,power | כן | רק המועד, חמישי בתשע | @press | @press?",
  both("2027-01-07 09:00", "900"), first=(r"דנה", r"לא אישר|דחת|דחה"), plan=[P("schedule_visit", "power", starts_at="2027-01-07 09:00", visit_kind="diagnosis"), P("send_estimate", "power")])
S(440, "schedule_visit", "customers", "כפתור 'קביעת מועד' בקול.", "@open:gs,drain | כן | ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")], first=(r"גיא",))
S(441, "send_estimate", "customers", "כפתור 'שליחת הצעת מחיר' בקול (טיוטה קיימת).", "@open:dk,tap | כן | @press", [upd("work_agreements", "tap", status="pending"), send("tap")], first=(r"דנה",))
S(442, "start_work", "customers", "כפתור 'התחלת העבודה' בקול.", "@open:dk,roof | כן | @press?", [upd("work_orders", "roof", status="in_progress", _optional=("started_at",))], first=(r"דנה",))
S(443, "finish_job", "customers", "כפתור 'סיום העבודה' בקול.", "@open:tm,pergola | כן | הפרגולה מותקנת ובדוקה | @press",
  [upd("work_orders", "pergola", status="completed"), new("work_events", work_order_id=("ref", "pergola"), visibility="customer"), message("completion", "pergola")], first=(r"תמר",))
S(444, "open_job", "customers", "כפתור 'עבודה חדשה' בקול.", "@open:ns | כן, החלפת שקע | נכון", [new("work_orders", customer_id=("ref", "ns"), status="open")], first=(r"נועה",))
S(445, "send_link", "customers", "כפתור וואטסאפ בקול.", "@open:gs,drain | תשלח לו וואטסאפ | @press", [send("drain")], first=(r"גיא",))
S(446, "read", "home", "מה עכשיו אחרי שנפתח על לקוח אחד: עובר לבא.", "@open:ml,paint | מה עכשיו? | הבא", about=("ml", "dk", "gs", "ap", "dl", "ra", "tm"), say=(r"משה",))
S(447, "record_note", "customers", "עוזבים באמצע וחוזרים.", "@open:ml,shutter | תרשום שהמסילה עקומה | @new-call | @press", [new("work_events", work_order_id=("ref", "shutter"), visibility="internal")],
  plan=[("record_note", "shutter", {"text": "המסילה עקומה"})])
S(448, "record_note", "customers", "כפתור עם שם, וחזרה לאותו כפתור אחרי קפיצה.", "@open:ap,leak | תרשום להביא אטם | נכון | @open:ap,leak | ואצלו גם דבק | נכון",
  [new("work_events", work_order_id=("ref", "leak"), visibility="internal"), new("work_events", work_order_id=("ref", "leak"), visibility="internal")], first=(r"פרץ",))

# ---- launch round, part B: sending again, the agent leads, free talk into the file
for n, screen, who, said, job in ((1, "job:paint", "משה לוי, ההצעה", "תשלח לו שוב את ההצעה | @press", "paint"),
                                  (2, "job:boiler", "רונית אברהם, בקשת האישור", "תשלח לה שוב את בקשת האישור | @press", "boiler"),
                                  (3, "home", "משה לוי, התוספת לתריס", "תשלח שוב למשה לוי את מה שמחכה בתריס | @press", "shutter"),
                                  (4, "job:shutter", "'נכון' לא שולח: צריך לחיצה", "תשלח לו את זה שוב | נכון | @press", "shutter")):
    M(f"send_again-{n}", who, screen, "לשלוח שוב את מה שמחכה לתשובה.", "", said, [message("again", job)], plan=[P("send_again", job)])
M("read-lead1", "what waits", "home", "לשאול מה עכשיו.", "", "מה עכשיו?", say=(r"מחכ",), answer="-")
M("read-lead2", "what was forgotten", "customers", "לשאול מה שכחת.", "", "מה שכחתי?", say=(r"שכחתם|מחכ",), answer="-")
M("record_note-lead", "free talk on a job", "job:leak", "לספר מה קרה בביקור: ממצא, מחיר והביקור הבא.", "",
  "הייתי אצלו, הצינור סדוק, צריך להחליף, ארבע מאות, אני חוזר ביום חמישי בעשר | @press | @press | @press? | @press?",
  [note("leak", "סדוק"), estimate("leak", "400"), visit("leak", "2027-01-07 10:00")], together=True,
  plan=[P("record_note", "leak", text="הצינור סדוק, צריך להחליף"), P("draft_estimate", "leak", items=[{"kind": "labor", "description": "החלפת צינור", "amount": "400"}]),
        P("schedule_visit", "leak", starts_at="2027-01-07 10:00", visit_kind="work")])

# ---- ending the customer's links: by press only; one is sent first, so there is something to end
for n, screen, who, said, jobkey in ((1, "job:paint", "משה לוי", "תבטל את הקישור ששלחתי", "paint"), (2, "job:shutter", "משה לוי, התריס", "שלחתי לאדם הלא נכון, תבטל את הקישור", "shutter"),
                                     (3, "job:boiler", "רונית אברהם", "תעצור את הקישור שלה", "boiler"), (4, "job:power", "דנה לוי", "שהקישור שלה יפסיק לעבוד", "power"),
                                     (5, "job:paint", "'נכון' לא מבטל: צריך לחיצה", "תבטל את הקישור | נכון", "paint"), (6, "job:leak", "אבי פרץ", "מספר לא נכון, תבטל את הקישורים", "leak")):
    M(f"stop_links-{n}", who, screen, "לבטל את הקישורים ששלחו ללקוח.", "", f"תשלח לו קישור | @press | {said} | @press",
      [message("link", jobkey), {"op": "any", "table": "portal_tokens", "key": None, "cols": {}, "optional": ()}], plan=[P("send_link", jobkey), P("stop_links", jobkey)])
