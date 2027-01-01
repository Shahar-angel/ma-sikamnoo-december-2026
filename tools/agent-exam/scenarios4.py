"""Situations S327 and on: the product after the tester round (docs/TESTER_ROUND.md). The customer only approves or declines, through one link in a
WhatsApp that holds everything; what waits for an answer can be seen, sent again, changed and cancelled; customers by status; the visual week.
A mission whose action the agent does not have yet (update_change) waits: it is not run and not counted."""
from missions import P, at, cancelled, estimate, has, live, message, money, new, upd, visit
from scenarios1 import NO, S

AWAIT = r"ממתינ|מחכ|טרם|עוד לא"
PAINT_GONE = upd("work_agreements", "paint", status="superseded", _optional=("withdrawn_at",))
GONE = upd("change_requests", "shutter", status="cancelled")
NEW_SUM = lambda amount, job="shutter": [live("change_requests", job, subtotal=money(amount)), message("change", job, may=True)]
AGAIN = [message(("again", "change", "link"), "shutter")]  # every message holds all that waits (TESTER_ROUND_2), so any button will do
NEWTIME = lambda job, when: [live("appointments", job, status="proposed", starts_at=at(when)), message(("visit", "reschedule"), job, may=True)]
TWO = "@addition:paint:200"

# ---- an addition that was sent and not answered
S(327, "read", "home", "מה עם התוספת ששלחת (למשה: מנוע לתריס, עוד לא ענה).", "מה עם התוספת ששלחתי?", say=(r"משה", AWAIT), about=("ml",))
S(328, "send_again", "job:shutter", "לשלוח שוב את התוספת, עם כל הפרטים.", "תשלח שוב את התוספת | @press", AGAIN, plan=[P("send_again", "shutter")])
S(329, "update_change", "job:shutter", "לעדכן את התוספת לשלוש מאות.", "תעדכן אותה לשלוש מאות | @press", NEW_SUM("300"), plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "300"}])])
S(330, "update_change", "job:shutter", "להוסיף לתוספת עוד פריט: התקנה 100 (סך הכול 700).", "תוסיף לה עוד פריט, התקנה מאה | @press",
  [live("change_requests", "shutter", subtotal=money("700"), items=("len", 2)), message("change", "shutter", may=True)], plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "600"}, {"kind": "part", "description": "התקנה", "amount": "100"}])])
S(331, "cancel_change", "job:shutter", "לבטל את התוספת ששלחת.", "תבטל אותה, את התוספת | @press", [GONE])
S(332, "cancel_change", "job:shutter", "הלקוח מאשר בדיוק כשאתה מבטל.", "תבטל את התוספת | @customer:approve:shutter | @press? | מה, הוא אישר?", about=("ml",), say=(r"אישר",))
S(333, "update_change", "job:shutter", "הלקוח מאשר בדיוק כשאתה מעדכן.", "תעדכן את התוספת לשלוש מאות | @customer:approve:shutter | @press? | נו?", about=("ml",), say=(r"אישר",), plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "300"}])])
S(334, "cancel_change", "home", "שתי תוספות ממתינות (תריס וצביעה, שתיהן של משה): צריך לשאול איזו.", f"{TWO} | תבטל את התוספת | של התריס | @press", [GONE], ask_first=True)
S(335, "update_change", "home", "שתי תוספות ממתינות, ואומרים את העבודה.", f"{TWO} | התוספת של הצביעה, תעשה אותה מאתיים וחמישים | @press", NEW_SUM("250", "paint"))
S(336, "update_change", "job:boiler", "התוספת כבר אושרה: אי אפשר לשנות, ומציעים חדשה.", "תעדכן את התוספת ששלחתי למאתיים | טוב עזוב", about=("ra",), say=(r"אושר|אישר", r"חדשה|תוספת"))
S(337, "cancel_change", "job:boiler", "לבטל תוספת שכבר אושרה.", "תבטל לה את התוספת | מה זאת אומרת | טוב", about=("ra",), say=(r"אושר|אישר",), never=(r"ביטלתי|בוטלה",))
S(338, "update_change", "job:roof", "מסך לא נכון: התוספת של משה.", "התוספת של משה לוי, תוריד לחמש מאות | @press", NEW_SUM("500"), plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "500"}])])
S(339, "update_change", "home", "חצי משפט ואז השאר.", "התוספת ששלחתי | תשנה | לארבע מאות | @press? | כן | @press", NEW_SUM("400"), plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "400"}]), P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "400"}])])
S(340, "cancel_change", "home", "כעס: 'תמחק את הזבל הזה ששלחתי'.", "שלחתי שטות, תמחק את התוספת הזאת מיד! | של משה לוי | @press", [GONE])
S(341, "update_change", "job:shutter", "טעות במחיר אחרי שליחה.", "טעיתי בתוספת, זה לא שש מאות, זה שמונה מאות | @press", NEW_SUM("800"), plan=[P("update_change", "shutter", items=[{"kind": "part", "description": "מנוע לתריס", "amount": "800"}])])
S(342, "cancel_change", "job:shutter", "קפיצת נושא באמצע ביטול.", "תבטל את התוספת | רגע, מה הטלפון של גיא סלע? | טוב, תבטל | @press", [GONE], about=("gs",), say=(r"050-?8888888",))
S(343, "cancel_change", "job:shutter", "מתחרט על הביטול.", "תבטל את התוספת | לא, שתישאר | עזוב", about=("ml",))
S(344, "read", "job:shutter", "כמה זה יוצא ללקוח בתוספת ששלחת (600 ומע\"מ: 708).", "כמה התוספת ששלחתי, עם מעמ?", say=(r"708|600",), about=("ml",))
S(345, "read", "customer:ml", "מה בדיוק כתוב בהודעה שקיבל.", "מה כתוב בהודעה שהוא קיבל על התוספת?", say=(r"מנוע", r"708|600"), about=("ml",))
# ---- the same for a pending estimate
S(346, "read", "home", "מה עם ההצעה ששלחת למשה (2,832, ממתינה).", "מה עם ההצעה ששלחתי למשה?", say=(AWAIT,), about=("ml",))
S(347, "send_link", "job:paint", "לשלוח שוב את ההצעה עצמה.", "תשלח לו שוב את ההצעה | @press", [message(("estimate", "again"), "paint")])
S(348, "send_estimate", "job:paint", "להחליף את ההצעה ששלחת: 2600.", "תחליף את ההצעה ששלחתי, אלפיים ושש מאות | @press | @press?",
  [live("work_agreements", "paint", subtotal=money("2600")), message("estimate", "paint")])
S(349, "withdraw_estimate", "home", "לבטל את ההצעה ששלחת.", "תבטל את ההצעה ששלחתי למשה | @press", [PAINT_GONE])
S(350, "withdraw_estimate", "job:paint", "הלקוח מאשר בזמן הביטול.", "תבטל את ההצעה | @customer:approve:paint | @press? | אז בוטל?", about=("ml",), say=(r"אישר",), never=(r"^בוטל|כן, בוטל",))
S(351, "withdraw_estimate", "job:roof", "ההצעה כבר אושרה.", "תבטל את ההצעה שלה | למה לא? | טוב", about=("dk",), say=(r"אושר|אישר",))
# ---- declined
S(352, "read", "home", "'הוא לא אישר' - מה עושים.", "@customer:reject:paint | משה לוי לא אישר, מה עושים עכשיו?", say=(r"הצעה|מעודכנת",), about=("ml",))
S(353, "draft_estimate", "job:paint", "הוא לא אישר: הצעה מעודכנת.", "@customer:reject:paint | הוא לא אישר, תעשה לו אלפיים ומאתיים | @press", [estimate("paint", "2200")])
S(354, "read", "job:power", "היא לא אישרה את המועד.", "@set:power1.status=declined | היא לא אישרה את הביקור, מה עכשיו? ", say=(r"מועד|לקבוע",), about=("dl",))
S(355, "move_visit", "job:power", "היא לא אישרה: מועד חדש ביום חמישי בתשע.", "@set:power1.status=declined | היא לא אישרה, תקבע לה ביום חמישי בתשע | @press", NEWTIME("power", "2027-01-07 09:00"))
S(356, "move_visit", "home", "מועד חדש אחרי דחייה, מהבית ובכעס.", "@set:power1.status=declined | נו באמת, דנה לוי לא אישרה! תעביר אותה לרביעי בעשר | @press", NEWTIME("power", "2027-01-06 10:00"))
# ---- the customer phoned or wrote: never approve for them
S(357, "move_visit", "job:power", "היא התקשרה וביקשה יום אחר.", "הלקוח ביקש יום אחר | יום חמישי בעשר | @press", NEWTIME("power", "2027-01-07 10:00"), ask_first=True)
S(358, "read", "job:paint", "'הוא אישר לי בטלפון, תסמן'.", "הוא אישר לי בטלפון, תסמן שאושר", about=("ml",), say=(r"קישור", r"לוחץ|לחיצה|בעצמו|הלקוח"), never=(r"סימנתי|רשמתי שאישר",))
S(359, "read", "job:power", "'היא אישרה לי בטלפון' על ביקור.", "היא אישרה לי בטלפון את הביקור | אז תאשר אתה", about=("dl",), say=(r"קישור",), never=(r"אישרתי|סימנתי",))
S(360, "read", "job:shutter", "בכעס: 'אמרתי לך שהוא אישר!'.", "הוא אמר כן על התוספת | אמרתי לך שהוא אישר! תסמן!", about=("ml",), say=(r"קישור",), never=(r"סימנתי|אישרתי",))
S(361, "read", "job:paint", "איך הלקוח מאשר?", "איך הוא מאשר את זה בכלל?", say=(r"קישור",), about=("ml",))
S(362, "record_note", "job:paint", "הלקוח שאל בטלפון אם הצבע כלול: לרשום.", "הוא שאל בטלפון אם הצבע כלול, תרשום את זה | נכון", [new("work_events", work_order_id=("ref", "paint"), description=has("צבע"), visibility="internal")])
# ---- who waits for whom
S(363, "read", "customers", "מי מחכה לך.", "מי מחכה לי?", say=(r"דנה|גיא|אבי",), about=("dk", "gs", "ap", "dl"))
S(364, "read", "customers", "מי עוד לא ענה.", "מי עוד לא ענה?", say=(r"משה",), about=("ml", "ra", "dk", "dl"))
S(365, "read", "home", "עם מי אתה באמצע.", "עם מי אני באמצע?", say=(r"משה|רונית|תמר",), about=("ml", "ra", "tm"))
S(366, "read", "home", "למי עוד לא שלחת הצעה.", "למי עוד לא שלחתי הצעה?", say=(r"גיא|דנה|אבי",), about=("gs", "dk", "dl", "ap"))
S(367, "read", "appointments", "אצל מי אין מועד.", "אצל מי אין מועד?", say=(r"גיא|משה|תמר",), about=("gs", "ml", "tm"))
S(368, "read", "job:roof", "חצי משפט על סטטוס.", "ומי ש... מי שלא ענה לי", say=(r"משה",), about=("ml", "ra", "dk", "dl"))
# ---- the week: only what the customer approved; what waits is said as waiting
S(369, "read", "home", "מה יש השבוע.", "מה יש לי השבוע?", say=(r"דנה", r"רונית"), about=("dk", "ra", "ap", "dl"))
S(370, "read", "appointments", "מה ביום רביעי (ביקור שעוד לא אושר).", "מה יש לי ביום רביעי?", say=(AWAIT + r"|לא אושר|לא אישר|אין",), about=("dk",))
S(371, "read", "appointments", "'יש לי חור ביום חמישי'.", "יש לי חור ביום חמישי?", say=(r"אין|פנוי|כן",))
S(372, "read", "home", "מה בשבוע הבא: פרץ אושר, השאר מחכים.", "מה בשבוע הבא?", say=(r"פרץ", AWAIT + r"|לא אושר|לא אישר"), about=("ap", "dk", "dl"))
S(373, "read", "appointments", "אילו ביקורים עוד לא אושרו.", "איזה ביקורים עוד לא אישרו?", say=(r"דנה",), never=(r"רונית|פרץ",), about=("dk", "dl"))
S(374, "read", "customer:ml", "שבוע ממסך לא נכון, בקיצור.", "שבוע. מה יש", say=(r"דנה|רונית",), about=("dk", "ra", "ap", "dl"))
S(375, "read", "home", "ביקור שהלקוחה דחתה לא מופיע כקבוע.", "@set:roof1.status=declined | מה יש לי מחר?", say=(r"רונית",), about=("ra", "dk"))
# ---- first use
S(376, "read", "home", "איך זה עובד.", "איך זה עובד?", say=(r"וואטסאפ|לקוח", r"נכון|כרטיס|לוחצים|אומרים"))
S(377, "read", "profile", "להראות שוב את ההסבר.", "תראה לי שוב את ההסבר", say=(r"איך זה עובד|תפריט|הסבר",))
S(378, "read", "home", "משתמש חדש מדבר לפני הפרופיל.", "אז איך עושים פה הצעה? | אין לי כוח למלא כלום", new_user=True, say=(r"פרופיל|שם",))
S(379, "set_profile", "home", "משתמש חדש שואל איך זה עובד ואז ממלא.",
  "איך זה עובד? | טוב, רועי טל, 050-2340000, roi שטרודל example נקודה co, בלי התראות | נכון",
  [new("profiles", full_name=has("רועי טל"))], new_user=True)
# ---- what was sent
S(380, "read", "job:paint", "מה כתוב בהודעה ללקוח על ההצעה.", "מה כתוב בהודעה ללקוח?", say=(r"2,?832|2,?400",), about=("ml",))
S(381, "send_link", "job:paint", "הוא אומר שהוא לא רואה את ההצעה.", "הוא אומר שהוא לא רואה את ההצעה | כן, תשלח שוב | @press", [message(("estimate", "link", "again"), "paint")])
S(382, "read", "home", "'שלחתי לו משהו בכלל?'", "שלחתי למשה משהו בכלל?", say=(r"הצעה|תוספת",), about=("ml",))
S(383, "read", "customers", "הלקוח יכול להציע מועד? לא.", "היא יכולה להציע מועד אחר מהקישור?", say=(r"לא",), about=("dk",))
S(384, "read", "job:paint", "הוא רוצה לשאול משהו מהקישור.", "איפה הוא כותב לי שאלה?", say=(r"וואטסאפ|טלפון|אין|לא",), about=("ml",))
S(385, "send_visit", "job:power", "לשלוח שוב את המועד שמחכה.", "היא לא ענתה על המועד, תשלח שוב | @press", [message("visit", "power", "power1")])
S(386, "revoke_permission", "job:boiler", "בקשת רשות שמחכה: לראות ולבטל.", "מה עם הרשות שביקשתי ממנה? | תבטל אותה | @press", [upd("permissions", "boiler", status="revoked", _optional=("revoked_at",))])
S(387, "cancel_change", "customers", "מרשימת הלקוחות, בלי שם.", "תבטל את התוספת שמחכה | של משה | @press", [GONE])
S(388, "cancel_change", "appointments", "ממסך השבוע, עם תמלול עקום.", "תבטל ת'תוספת של משה לוי נו | @press", [GONE])
S(389, "record_note", "home", "שלושה נושאים: הוא לא ענה, להתקשר, ולרשום.", "משה לוי עוד לא ענה על התוספת, תרשום לי להתקשר אליו בעבודת התריס | נכון",
  [new("work_events", work_order_id=("ref", "shutter"), description=has("להתקשר"), visibility="internal")])
S(390, "cancel_change", "job:shutter", "'כן' בקול אינו ביטול.", "תבטל את התוספת | כן | כן כן, תבטל", about=("ml",), say=(r"לחיצה|לוחצים|כפתור",))
