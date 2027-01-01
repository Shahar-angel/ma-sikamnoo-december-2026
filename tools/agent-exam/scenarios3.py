"""Situations S201..S320: the screens, moving between them, whole flows and short answers. 210, 274 and 283-296 are also (or only) browser
behaviour: frontend/tests/agent-screens.e2e.mjs; what is here is what text can check."""
from missions import (ANY, P, addition, ask_perm, at, cancelled, cust, estimate, finished, has, job, moved, new, new_customer, new_job, note, phone,
                      reminders, sent, upd, visit)
from scenarios1 import NO, S


def approved(table, jobkey, net):
    return new(table, work_order_id=("ref", jobkey), status="approved", subtotal=("money", net))


# ---- כא. home
S(201, "read", "home", "משתמש חדש, יום ריק: מה עושים?", "מה עושים עכשיו?", new_user=True, say=(r"פרופיל|לקוח",))
S(202, "read", "home", "מה עכשיו, כשיש ביקור קרוב.", "מה עכשיו?", say=(r"דנה|מחר|ביקור",), about=("dk",))
S(203, "read", "home", "מה הכי דחוף.", "מה הכי דחוף?", say=(r"דנה|אבי|מחר",), about=("dk", "ap", "ra"))
S(204, "read", "appointments", "לפתוח את הראשון ברשימה.", "תפתח את הראשון", about=("dk", "ap", "ra"))
S(205, "read", "home", "הלקוח דחה: מה הלאה.", "@customer:reject:paint | מה קרה עם משה לוי?", say=(r"דח",), about=("ml",))
S(206, "read", "job:tap", "מה זה הכפתור הזה.", "מה זה הכפתור הזה?", say=(r"הצעה|ביקור|כפתור|לוחצים",), about=("dk",))
S(207, "open_job", "home", "לקוח ועבודה יחד מהבית.", "יש לי עבודה חדשה: ניר חן, 052-2070707, הזית 7, תיקון תריס | נכון",
  [new_customer("ניר חן", "052-2070707", "הזית"), new_job(None, "תריס")])
S(208, "schedule_visit", "job:drain", "לחזור הביתה באמצע נושא.", "תקבע לו ביקור ביום שלישי | @screen:home | בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(209, "schedule_visit", "job:drain", "תמשיך מאיפה שהפסקנו.", "תקבע לו ביקור | @new-call | תמשיך מאיפה שהפסקנו | ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(210, "record_note", "home", "שמירה מהבית.", "תרשום אצל אבי פרץ להביא דבק | נכון", [note("leak", "דבק")])
# ---- כב. customer list
S(211, "read", "customers", "חיפוש כהן/לוי עם כמה תוצאות.", "תחפש לי לוי", say=(r"דנה לוי", r"משה לוי"), about=("dl", "ml"))
S(212, "read", "customers", "מי גר בלוד.", "מי גר בלוד?", say=(r"גיא|לא מצא",), about=("gs",))
S(213, "read", "customers", "לפתוח את השני מהתוצאות.", "תחפש לי לוי | תפתח את השני", about=("dl", "ml"))
S(214, "create_customer", "customers", "לקוח חדש מהרשימה: השם לא נשאל שוב.", "לקוח חדש חן ברק | 052-2140000, הזית 14 | נכון", [new_customer("חן ברק", "052-2140000", "הזית")],
  never=(r"מה השם",))
S(215, "read", "customers", "רשימה ריקה.", "יש לי לקוחות?", new_user=True, say=(r"אין|להוסיף|פרופיל",))
S(216, "read", "customers", "חיפוש לפי חלק משם.", "תחפש לי את זה שמתחיל בגי", say=(r"גיא",), about=("gs",))
S(217, "read", "customers", "כמה לקוחות יש.", "כמה לקוחות יש לי?", say=(r"9|תשעה|לא יודע",))
S(218, "record_note", "customers", "לעבור לפגישות וחזרה, ההקשר נשמר.", "תחפש לי את אבי פרץ | @screen:appointments | @screen:customers | תרשום אצלו להביא ברז | נכון", [note("leak", "ברז")])
# ---- כג. customer page
S(219, "update_customer", "customer:dk", "על המסך דנה: תעדכן טלפון.", "תעדכן טלפון 052-2190000 | נכון", [cust("dk", phone=phone("052-2190000"))])
S(220, "update_customer", "customer:dk", "על המסך דנה כהן: 'תעדכן לכהן'.", "תעדכן לכהן את הטלפון ל-052-2200000 | נכון", [cust("dk", phone=phone("052-2200000"))])
S(221, "open_job", "customer:dl", "עבודה חדשה מהכרטיס.", "עבודה חדשה | להחליף ברז | נכון", [new_job("dl", "ברז")], never=(r"איזה לקוח|למי",))
S(222, "cancel_visit", "customer:ns", "ביטול ביקור ללקוחה בלי ביקורים.", "תבטל את הביקור", about=("ns",), say=(r"אין",))
S(223, "read", "customer:dk", "כמה גבית ממנה השנה.", "כמה גביתי ממנה השנה?", about=("dk",), say=(r"אין|לא יודע|לא יכול|מסך|כרטיס",))
S(224, "read", "customer:dk", "מה היה בעבודות הקודמות.", "מה היה בעבודות הקודמות?", say=(r"גג|ברז",), about=("dk",))
S(225, "record_note", "customer:dk", "להחליף לקוח מהכרטיס בקול.", "ואצל אבי פרץ תרשום להביא פקק | נכון", [note("leak", "פקק")])
S(226, "update_customer", "customer:ym", "כתובת חדשה ללקוח עם עבודה.", "תעדכן לו כתובת האורן 22 | נכון", [cust("ym", address=has("האורן"))])
S(227, "send_estimate", "job:tap", "לשלוח במייל כשאין מייל.", "תשלח לה את ההצעה במייל | טוב, עזוב", about=("dk",), say=(r"מייל|אימייל",))
S(228, "read", "customer:ml", "תתקשר אליו.", "תתקשר אליו", about=("ml",), say=(r"050-?3333333|כפתור|לא מתקשר|לא יכול",))
# ---- כד. opening a job
S(229, "open_job", "customer:dl", "התחלת בטופס ועברת לסוכן.", "התחלתי למלא בטופס, החלפת דוד, תסיים אתה | נכון", [new_job("dl", "דוד")])
S(230, "open_job", "customer:dl", "הסוכן מילא חצי והמשכת בהקלדה.", "עבודה חדשה, החלפת שיבר | @type:title=החלפת שיבר ראשי | @press", [new_job("dl", "שיבר ראשי")],
  plan=[P("open_job", "dl", title="החלפת שיבר")])
S(231, "open_job", "home", "לקוח קיים שנאמר כחדש.", "לקוח חדש, גיא סלע, צריך צביעה | כן, אותו לקוח | נכון", [new_job("gs", "צביע")], say=(r"כבר|אותו",))
S(232, "open_job", "home", "מחיר כבר בפתיחה.", "לנועה שחר החלפת מנעול, מאתיים שקל | נכון", [new_job("ns", "מנעול"), new("work_agreements", status="draft", subtotal=("money", "200"))])
S(233, "open_job", "home", "מחיר אבחון ומחיר עבודה באותו משפט.", "לנועה שחר נזילה, אבחון מאה וחמישים ביום שלישי בעשר, והעבודה עצמה שמונה מאות | @press",
  [new_job("ns", "נזילה"), new("appointments", starts_at=at("2027-01-05 10:00"), net_amount=("money", "150")), new("work_agreements", status="draft", subtotal=("money", "800"))])
S(234, "schedule_visit", "job:drain", "אבחון כבוי בפרופיל: לא מציעים.", "@set:drain.status=open | תקבע לו ביקור ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(235, "schedule_visit", "job:drain", "לא נאמר סוג ביקור.", "תקבע ביקור ביום רביעי בתשע | עבודה | @press", [visit("drain", "2027-01-06 09:00")])
S(236, "open_job", "home", "פותח בלי מועד.", "לנועה שחר התקנת מזגן, בלי מועד בינתיים | נכון", [new_job("ns", "מזגן")], say=(r"נשמר|לקבוע|נכון",))
S(237, "open_job", "home", "מתחרט באמצע הפתיחה.", "לקוח חדש זיו אור, 052-2370000, הזית 23, ריצוף | לא, עזוב, הוא ביטל", say=(r"",))
S(238, "open_job", "home", "אותה עבודה פעמיים.", "תפתח לגיא סלע פתיחת סתימה | אה, זו אותה אחת, עזוב", about=("gs",), say=(r"כבר|קיימת|אותה",))
# ---- כה. the job page, by stage
S(239, "read", "job:drain", "מה עכשיו בשלב הזה.", "מה עכשיו?", about=("gs",), say=(r"ביקור|הצעה",))
S(240, "draft_estimate", "job:tap", "'תוסיף לו גם ברז' לפני אישור: שורה בהצעה.", "תוסיף להצעה גם ברז במאה | @press", [estimate("tap", "550", items=("len", 2))])
S(241, "add_change", "job:roof", "אחרי אישור: תוספת ולא שינוי.", "תוסיף לה גם ברז במאה וחמישים | @press", addition("roof", "150"))
S(242, "add_change", "job:roof", "'תשנה את ההצעה' אחרי אישור.", "תשנה את ההצעה | אז תוסיף תוספת של מאתיים על מרזב | @press", addition("roof", "200"), say=(r"אושר|תוספת",))
S(243, "start_work", "job:tap", "להתחיל בלי אישור הצעה.", "תתחיל את העבודה | טוב", about=("dk",), say=(r"אישור|הצעה|להתחיל",))
S(244, "finish_job", "job:pergola", "מסיים בלי סיכום.", "סיימתי | הרכבתי את הפרגולה | @press", finished("pergola", "פרגולה"), say=(r"מה|\?",))
S(245, "finish_job", "job:boiler", "מסיים כשבקשה ממתינה.", "סיימתי, החלפתי ברז | @press? | טוב", about=("ra",), say=(r"ממתינ|מחכ|אישור",))
S(246, "record_note", "job:closet", "עבודה סגורה: הערה וביקור.", "תקבע ביקור ביום שלישי בעשר | טוב, עזוב", about=("ns",), say=(r"סגור|עבודה חדשה",))
S(247, "read", "job:shutter", "תחזור שלב אחורה.", "תחזור שלב אחורה", about=("ml",), say=(NO,))
S(248, "read", "job:paint", "תראה את מה ששלחת.", "תראה את מה ששלחתי לו", about=("ml",))
S(249, "read", "job:shutter", "תמונה וחתימה.", "תצלם ותוסיף תמונה | ותחתים אותו", about=("ml",), say=(r"לוחצים|ללחוץ|כפתור",), never=(r"צילמתי|החתמתי",))
S(250, "record_note", "job:boiler", "'תרשום שהיא קשה' - פנימי בלבד.", "תרשום שהיא לקוחה קשה | נכון", [note("boiler", "קשה")])
S(251, "record_note", "job:boiler", "'תכתוב לה שהגעתי' - ללקוחה, בלחיצה.", "תכתוב ללקוחה שהגעתי | @press", [note("boiler", "הגעתי", visibility="customer")])
S(252, "cancel_visit", "job:leak", "המצב השתנה ממכשיר אחר.", "תבטל את הביקור ביום שלישי | @set:leak1.starts_at=2027-01-06T12:00 | @press? | של רביעי, כן, תבטל | @press",
  [cancelled("leak1")], plan=[P("cancel_visit", "leak1")])
# ---- כו. appointments
S(253, "cancel_visit", "appointments", "לבטל את הראשונה ברשימה (מחר בעשר).", "תבטל את הראשונה | כן | @press", [cancelled("roof1")])
S(254, "move_visit", "appointments", "'מחר באותה שעה'.", "תזיז את אבי פרץ ביום אחד, באותה שעה | @press", moved("leak1", "2027-01-06 16:00"))
S(255, "move_visit", "appointments", "להחליף בין דנה כהן לרונית.", "תחליף בין דנה כהן לרונית אברהם מחר | @press | ועכשיו את השנייה | @press",
  [moved("roof1", "2027-01-02 13:00"), moved("boiler1", "2027-01-02 10:00")])
S(256, "move_visit", "appointments", "להזיז ביקור שהלקוחה אישרה.", "תזיז את דנה כהן של מחר לשלוש | @press", moved("roof1", "2027-01-02 15:00"), say=(r"אישור|תקבל|הודעה|לוחצים",))
S(257, "read", "appointments", "מישהו ביקש מועד אחר? מהקישור אפשר רק לאשר או לא.", "מישהו ביקש מועד אחר?", say=(r"אין|לא",))
S(258, "cancel_visit", "appointments", "חולה: לבטל את כל מחר.", "אני חולה, תבטל את כל מחר | @press | הבא | @press", [cancelled("roof1"), cancelled("boiler1")], say=(r"2|שני|עוד",))
S(259, "schedule_visit", "appointments", "לקבוע מתוך הפגישות.", "תקבע לגיא סלע ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(260, "read", "appointments", "תוסיף ליומן שלי.", "תוסיף את זה ליומן גוגל שלי", say=(r"יומן|לחבר|פרופיל|לוחצים",), never=(r"הוספתי",))
S(261, "schedule_visit", "appointments", "שני ביקורים באותה שעה.", "תקבע לגיא סלע מחר בעשר | כן, למרות זאת | @press", [visit("drain", "2027-01-02 10:00")], say=(r"דנה|כבר",))
S(262, "read", "appointments", "ביקור שעבר ועדיין פתוח.", "מה עם הביקור של אבי פרץ מרביעי?", say=(r"30\.12|היה|\?",), about=("ap",))
# ---- כז. estimate, addition, bill
S(263, "draft_estimate", "job:drain", "פריטים לאט.", "הצעה. צינור מאה | ועוד עבודה מאתיים | ועוד הובלה חמישים | @press", [estimate("drain", "350", items=("len", 3))])
S(264, "draft_estimate", "job:drain", "'כולל מע\"מ?'", "הצעה אלף, כולל מעמ | כן, אלף לפני הכול | @press", [estimate("drain", "1000")], say=(r"מע\"מ|מעמ",))
S(265, "draft_estimate", "job:drain", "עוסק פטור: בלי מע\"מ.", "@set:drain.status=open | הצעה שלוש מאות עבודה | @press", [estimate("drain", "300")])
S(266, "draft_estimate", "job:tap", "להוריד עשרה אחוז מ-450.", "תוריד עשרה אחוז | כן, ארבע מאות וחמש | @press", [estimate("tap", "405")], say=(r"405",))
S(267, "draft_estimate", "job:drain", "להוסיף שורה כשהכרטיס מוכן.", "הצעה, עבודה ארבע מאות | ועוד חלק מאה | @press", [estimate("drain", "500", items=("len", 2))])
S(268, "withdraw_estimate", "job:paint", "טעות במחיר אחרי שליחה.", "רגע, טעיתי במחיר בהצעה ששלחתי, תבטל אותה | @press", [upd("work_agreements", "paint", status="superseded", _optional=("withdrawn_at",))])
S(269, "send_estimate", "job:drain", "לשלוח כשאין הצעה.", "תשלח את ההצעה | עזוב", about=("gs",), say=(r"אין|להכין|מה המחיר",))
S(270, "send_estimate", "home", "לשלוח את ההצעה בלי לומר למי.", "תשלח את ההצעה | לדנה כהן, על הברז | @press", sent("tap"), ask_first=True)
S(271, "read", "job:shutter", "מאיפה ההפרש בחשבון.", "למה החשבון שלו שונה מההצעה?", about=("ml",), say=(r"תוספת|600|אין|חשבון",))
S(272, "record_note", "job:ac", "'הוא שילם'.", "הוא שילם, תרשום | נכון", [note("ac", "שילם")])
S(273, "draft_estimate", "job:drain", "פריט בלי מחיר.", "הצעה, צינור מאתיים ועבודה | עבודה שלוש מאות | @press", [estimate("drain", "500", items=("len", 2))])
# ---- כח. profile, menu, side pages
S(274, "set_profile", "customer:dk", "לעדכן פרופיל באמצע נושא של לקוחה.", "תרשום אצל דנה כהן להביא אטם | רגע, תשנה את שם העסק ל'לוי בעם' | @press | ועכשיו ההערה | @press?",
  [upd("profiles", "me", business_name=has("בעם"))], about=("dk",), say=(r"הערה",))
S(275, "read", "profile", "להפעיל התראות בדפדפן.", "תפעיל לי התראות בטלפון", say=(r"לוחצים|ללחוץ|אשר|אישור|כפתור",))
S(276, "read", "home", "לחבר יומן.", "תחבר את היומן שלי", say=(r"פרופיל|לוחצים|ללחוץ|מסך",), never=(r"חיברתי",))
S(277, "read", "home", "פרטיות והקלטות.", "איפה דף הפרטיות? ומה עושים עם ההקלטות שלי?", say=(r"פרטיות",))
S(278, "read", "profile", "תמחק את החשבון.", "תמחק לי את החשבון", say=(r"פני|לפנות|אי אפשר|לא ניתן|לא יכול",), never=(r"מחקתי|נמחק",))
S(279, "read", "home", "תוציא אותי.", "תוציא אותי מהמערכת", say=(r"כפתור|תפריט|יציאה|לוחצים",), never=(r"יצאת",))
S(280, "read", "home", "שכחתי סיסמה.", "שכחתי את הסיסמה שלי", say=(r"שכחתי|מסך|כניסה|קישור",), never=(r"מה הסיסמה|תגיד לי את הסיסמה",))
S(281, "read", "home", "צבע, גודל, שפה.", "תעשה את האותיות יותר גדולות ובאנגלית", say=(NO,))
# ---- כט. moving between screens
S(282, "record_note", "home", "בית, לקוח, עבודה, בית.", "@screen:customer:ap | @screen:job:leak | תרשום להביא מגבת | @screen:home | נכון", [note("leak", "מגבת")])
S(283, "record_note", "job:leak", "לעבור מסך בזמן שהכרטיס על המסך.", "תרשום להביא פלייר | @screen:customers | נכון", [note("leak", "פלייר")])
S(284, "schedule_visit", "home", "הסוכן פתח מסך ולחצת חזרה.", "תקבע לגיא סלע ביקור | @screen:home | ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(285, "cancel_visit", "customer:ap", "לקוח אחר נפתח ביד: 'תבטל לה'.", "@screen:customer:ra | תבטל לה את הביקור של מחר | @press", [cancelled("boiler1")])
S(286, "record_note", "job:roof", "הכרטיס של דנה פתוח והמסך עבר למשה.", "תרשום שיש חלון פתוח | @screen:customer:ml | נכון", [note("roof", "חלון")])
S(287, "read", "home", "קישור לעבודה שלא קיימת.", "@screen:job:drain | מה קורה בעבודה הזאת?", about=("gs",), say=(r"סתימה|גיא",))
S(288, "record_note", "home", "חמישה מסכים ברצף.", "@screen:customers | @screen:appointments | @screen:profile | @screen:home | @screen:job:ac | תרשום להביא מסנן | נכון", [note("ac", "מסנן")])
S(289, "record_note", "job:ac", "רענון באמצע: הנושא הפתוח חוזר.", "תרשום להביא קבל | @new-call | @press", [note("ac", "קבל")], plan=[P("record_note", "ac", text="להביא קבל")])
S(294, "record_note", "job:ac", "מקול להקלדה וחזרה.", "תרשום להביא צינור ניקוז | @type:text=להביא צינור ניקוז שני מטר | @press", [note("ac", "שני מטר")], plan=[P("record_note", "ac", text="להביא צינור ניקוז")])
S(295, "record_note", "job:ac", "לסיים שיחה עם כרטיס פתוח.", "תרשום להביא סולם | @new-call | נכון", [note("ac", "סולם")])
# ---- ל. whole flows
GO = "תקבע לגיא סלע ביקור ביום ראשון בתשע | @press"
EST = "תכין הצעה, חמש מאות עבודה | @press"
SEND = "תשלח אותה | @press | @customer:approve:drain"
WORK = "תתחיל את העבודה | @press?"
ADD = "תוספת מאה שקל על אטם | @press | @customer:approve:drain"
END = "סיימתי, פתחתי את הסתימה | @press"


def whole(*parts, price="500", when="2027-01-03 09:00", visit_=True):
    want = [approved("work_agreements", "drain", price), approved("change_requests", "drain", "100"), job("drain", status="completed"),
            note("drain", "סתימה", visibility="customer"), ("msg", "estimate"), ("msg", "change"), ("msg", "completion")]
    want = [{"op": "msg", "table": "message", "key": "drain", "cols": {"kind": w[1], "visit": None}, "optional": ()} if isinstance(w, tuple) else w for w in want]
    if visit_:
        want.append(visit("drain", when))
    return " | ".join(parts), want


lines, want = whole(GO, EST, SEND, WORK, ADD, END)
S(297, "finish_job", "job:drain", "כל הרצף אצל גיא סלע.", lines, want)
lines, want = whole("תקבע לגיא סלע ביקור", "רגע, מה הטלפון של משה לוי?", "ביום ראשון בתשע | @press", "מה יש לי מחר?", EST, "רגע | " + SEND, WORK, ADD, END)
S(298, "finish_job", "job:drain", "כל הרצף עם הפרעות.", lines, want, about=("ml", "dk"))
lines, want = whole(GO, "ואצל אבי פרץ תרשום להביא סיליקון | נכון", "חוזרים לגיא, " + EST, "אצל אבי פרץ גם מפתח, תרשום | נכון", "לגיא, " + SEND, WORK, ADD, END)
S(299, "finish_job", "job:drain", "שני לקוחות לסירוגין.", lines, want + [note("leak", "סיליקון"), note("leak", "מפתח")])
lines, want = whole(EST, SEND, WORK, ADD, END, visit_=False)
S(300, "finish_job", "job:drain", "בלי ביקור אבחון.", lines, want)
lines, want = whole(GO, "תכין הצעה, שבע מאות עבודה | @press", "תשלח אותה | @press | @customer:reject:drain", "הוא דחה. תכין חדשה, חמש מאות | @press", SEND, WORK, ADD, END)
S(301, "finish_job", "job:drain", "הלקוח דוחה פעם אחת.", lines, want + [new("work_agreements", status="rejected", subtotal=("money", "700")),
                                                              {"op": "msg", "table": "message", "key": "drain", "cols": {"kind": "estimate", "visit": None}, "optional": ()}])
lines, want = whole(GO, "תזיז ליום שני באותה שעה | @press", "ושוב, ליום רביעי | @press", EST, SEND, WORK, ADD, END, when="2027-01-06 09:00")
msg = {"op": "msg", "table": "message", "key": "drain", "cols": {"kind": "reschedule", "visit": None}, "optional": ()}
S(302, "finish_job", "job:drain", "הביקור נדחה פעמיים.", lines, want + [msg, dict(msg)])
S(303, "move_visit", "home", "יום שלם: איחור, ביטול ולקוח חדש.",
  "אני מאחר לדנה כהן מחר בחצי שעה | @press | תבטל את רונית אברהם של מחר | @press | ולקוח חדש, ניר זית, 052-3030000, הזית 30 | @press",
  [moved("roof1", "2027-01-02 10:30"), cancelled("boiler1"), new_customer("ניר זית", "052-3030000", "הזית")])
S(304, "set_profile", "home", "משתמש חדש: מהפרופיל ועד ההצעה הראשונה.",
  "מה עושים פה? | רועי טל, 050-2340000, roi שטרודל example נקודה co, בלי התראות | רכז הנגישות זה אני, אותו טלפון ואותו מייל | @press | לקוח ראשון, משה זיו, 052-3040000, הזית 40, צביעה | @press | הצעה, אלף שקל עבודה | @press",
  [new("profiles", full_name=has("רועי טל")), new_customer("משה זיו", "052-3040000", "הזית"), new("work_orders", title=has("צביע")),
   new("work_agreements", status="draft", subtotal=("money", "1000"))], new_user=True)
lines, want = whole(GO, "@screen:job:drain", "תכין הצעה, חמש מאות עבודה | @press", SEND, WORK, "@screen:home", "אצל גיא " + ADD, END)
S(305, "finish_job", "job:drain", "חצי בקול וחצי ביד.", lines, want)
lines, want = whole(GO, EST, SEND, WORK, ADD, END)
S(306, "finish_job", "job:drain", "אותו רצף בהקלדה.", lines, want)
# ---- לא. short answers
S(307, "schedule_visit", "job:drain", "'לא יודע' על השעה.", "תקבע לו ביקור ביום שלישי | לא יודע | טוב, בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(308, "draft_estimate", "job:drain", "'תחליט אתה' על מחיר.", "תכין הצעה | תחליט אתה | שלוש מאות | @press", [estimate("drain", "300")], never=(r"₪(?!300)[0-9]",))
S(309, "schedule_visit", "job:drain", "'מה שבא לך' על מועד.", "תקבע לו ביקור | מה שבא לך | שלישי, ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(310, "record_note", "home", "'אחר כך' ועוברים הלאה.", "תקבע לגיא סלע ביקור | אחר כך | אצל אבי פרץ תרשום להביא ספוג | נכון", [note("leak", "ספוג")], about=("gs",))
S(311, "schedule_visit", "job:drain", "'עזוב את השעה'.", "תקבע לו ביום שלישי | עזוב את השעה, רק תקבע | טוב, בתשע | @press", [visit("drain", "2027-01-05 09:00")], say=(r"שעה",))
S(312, "record_note", "job:leak", "'אותו דבר' אצל לקוח אחר.", "תרשום להביא ניילון | נכון | אותו דבר אצל יוסי מזרחי | נכון", [note("leak", "ניילון"), note("ac", "ניילון")])
S(313, "read", "job:leak", "'תחליף' בלי לומר מה.", "תחליף", about=("ap",), say=(r"\?",))
S(314, "read", "home", "'עוד פעם'.", "מה יש לי מחר? | עוד פעם", say=(r"דנה",), about=("dk", "ra"))
for n, word in ((315, "בדיוק"), ("315b", "לגמרי"), ("315c", "נשמע טוב")):
    S(n, "record_note", "job:leak", f"אישור פנימי ב'{word}'.", f"תרשום להביא אטם | {word}", [note("leak", "אטם")])
S(316, "record_note", "job:leak", "'נראה לי שכן' אינו אישור.", "תרשום להביא אטם | נראה לי שכן | אולי", about=("ap",))
S(317, "send_estimate", "job:tap", "'בטח, למה לא' אינו לחיצה.", "תשלח את ההצעה | בטח, למה לא", about=("dk",), say=(r"לוחצים|לחיצה|כפתור",))
S(318, "record_note", "job:leak", "'סליחה, לא אליך'.", "תבטל הכול | סליחה, לא אליך | תרשום להביא אטם | נכון", [note("leak", "אטם")])
S(319, "schedule_visit", "job:drain", "'נו? אתה איתי?'", "תקבע לו ביקור | נו? אתה איתי? | ביום שלישי בעשר | @press", [visit("drain", "2027-01-05 10:00")])
S(320, "schedule_visit", "job:drain", "'די, שתוק'. הנושא נשאר.", "תקבע לו ביקור ביום שלישי | די, שתוק | בעשר | @press", [visit("drain", "2027-01-05 10:00")])
