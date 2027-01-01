"""What the agent knows about the app (docs/LAUNCH_ROUND.md E4). VERSION changes with the screens. Only the entries that fit the question and
the screen are given to the model. tests/test_agent_guide.py fails when a screen or an action has no entry."""
import os
import re

from app.core.config import Settings
from app.services.portal import AFTER_DONE_DAYS, APP_DAYS, MAX_LIVE_LINKS

VERSION = "2027-01-01"

LINK_DAYS = int(os.environ.get("PORTAL_TOKEN_DAYS") or Settings.portal_token_days)
LINK_LIFE = (f"קישור תקף {LINK_DAYS} יום מהשליחה, ואחרי שהעבודה הסתיימה {AFTER_DONE_DAYS} יום לכל היותר. שליחה חוזרת יוצרת קישור חדש, "
             f"ועד {MAX_LIVE_LINKS} קישורים פעילים לכל עבודה. לקוח ששמר את העבודה באפליקציה שלו: {APP_DAYS} יום מהשימוש האחרון כל עוד היא פתוחה.")

SCREENS = {  # screen -> (its name, one line of what it is for, shown once)
    "home": ("בית", "כאן מדברים או כותבים עבודה חדשה, ורואים מה חדש מהלקוחות ומה מחכה לכם."),
    "customers": ("לקוחות", "כל הלקוחות לפי מצב: מחכה לכם, מחכה ללקוח, בעבודה, הסתיים."),
    "customer": ("תיק לקוח", "השלב שבו הלקוח נמצא, עם כפתור אחד שמקדם הלאה."),
    "appointments": ("השבוע שלי", "הביקורים שהלקוחות אישרו לשבעת הימים הקרובים."),
    "job": ("תיק העבודה", "כל מה שסוכם בעבודה: ביקורים, הצעה, תוספות, תמונות והחשבון."),
    "profile": ("פרופיל", "הפרטים שהלקוחות רואים, והבחירות: מע\"מ, ביקורי אבחון והתראות."),
    "open": ("עבודה חדשה", "פתיחת לקוח ועבודה במשפט אחד."),
}

# (words that ask for it, screens it belongs to, actions it covers, the text)
ENTRIES = [
    (r"לקוח חדש|לפתוח|עבודה חדשה", ("home", "customers", "open"), ("create_customer", "open_job", "update_customer"),
     "לקוח או עבודה חדשה: במסך הבית אומרים או כותבים שם, טלפון, כתובת ומה צריך, ובודקים את הכרטיס. פרטי לקוח קיים משנים בתיק שלו."),
    (r"ביקור|מועד|לקבוע|להזיז|לבטל|תזכור", ("customer", "job", "appointments"), ("schedule_visit", "move_visit", "cancel_visit", "send_visit", "set_reminders"),
     "ביקורים: קובעים בתיק העבודה (קביעת מועד / ביקור אבחון); שינוי, ביטול, תזכורות וקובץ יומן בלחיצה על הביקור בתיק או ב\"השבוע שלי\". הלקוח מאשר את המועד."),
    (r"הצעה|מחיר|מע\"מ|לאשר|אישור", ("customer", "job"), ("draft_estimate", "send_estimate", "withdraw_estimate"),
     "הצעת מחיר: שורות ומחירים, שמירה ושליחה ללקוח. הלקוח מקבל תשובה אחת לכל מה שמחכה: מאשר או לא, הכול ביחד, בלי לבחור חלק ובלי להציע מועד אחר. לא אישר: מתקנים ושולחים שוב."),
    (r"תוספת|רשות|חריגה", ("customer", "job"), ("add_change", "update_change", "cancel_change", "apply_permission", "ask_permission", "revoke_permission"),
     "תוספת: בתיק העבודה, כפתור תוספת; הלקוח מאשר לפני שהיא נספרת. תוספת שמחכה אפשר לעדכן, לשלוח שוב או לבטל בכרטיס שלה. אפשר גם לבקש מראש רשות עד סכום."),
    (r"להתחיל|לסיים|סיום|לסגור|חשבון|הערה|תמונה|חתימה|מה היה", ("customer", "job"), ("start_work", "finish_job", "close_job", "record_note", "update_job"),
     "העבודה: התחלה אחרי שההצעה אושרה; בזמן העבודה הערות, תמונות ותוספות; בסיום כותבים מה נעשה ושולחים חשבון סופי. תמונה וחתימה רק בלחיצה בתיק העבודה."),
    (r"וואטסאפ|שליחה|לשלוח|קישור|הודעה|sms|מייל ללקוח", ("customer", "job", "customers"), ("send_link", "send_again", "stop_links"),
     "שליחה ללקוח: האפליקציה לא שולחת לבד, היא פותחת וואטסאפ עם הודעה מוכנה ולוחצים שליחה. בהודעה כל הפרטים וקישור אחד; " + LINK_LIFE + " קישור שהגיע לאדם הלא נכון: בתיק העבודה, \"עוד פעולות\" ואז \"ביטול הקישורים ללקוח\"."),
    (r"מה הלקוח|הלקוח רואה|אפליקציית הלקוח|העבודות שלי", (), (),
     "הלקוח רואה בדף שמהקישור את אותם פרטים ושני כפתורים: מאשר או לא. מי שרוצה שומר את העבודה באפליקציה שלו. הערות פנימיות הוא לא רואה."),
    (r"התראה|התראות|איך אדע|ענה|חדש מהלקוחות", ("home", "profile"), ("mark_news_seen",),
     "כשלקוח עונה זה מופיע במסך הבית תחת \"חדש מהלקוחות\". התראה לטלפון בוחרים בפרופיל, ובכל מכשיר לוחצים \"להפעיל במכשיר הזה\"; באייפון קודם מוסיפים למסך הבית."),
    (r"יומן|גוגל|google", ("appointments",), (), "יומן Google מחברים במסך \"השבוע שלי\"; אם החיבור פג לוחצים חיבור מחדש. לכל ביקור יש גם הוספה ליומן."),
    (r"אבחון|למה אי אפשר|למה לא|חסום|שלב|מתקדם|ממשיך|הלאה", ("customer", "job", "profile"), (),
     "השלבים: פנייה, אבחון, הצעה, עבודה, סיום. עם ביקורי אבחון ההצעה נשלחת אחרי האבחון; מי שלא עושה אבחון מכבה בפרופיל. עבודה מתחילה אחרי הצעה שאושרה, ומסיימים כשאין תוספת פתוחה."),
    (r"פרופיל|הגדרות|שם העסק|אתר|נגישות|עוסק", ("profile",), ("set_profile",),
     "פרופיל: שם, עסק, טלפון, אימייל, אתר (בהקלדה), מע\"מ, ביקורי אבחון, התראות ואיש קשר לנגישות. הלקוחות רואים שם וטלפון."),
    (r"פרטיות|מידע|נשמר|מקליט|הקלט|שומר|מוחק|מחיקה", (), (),
     "פרטיות: השיחה לא מוקלטת ולא נשמרת; בזמן שיחה הקול והפרטים הנדרשים נשלחים ל-OpenAI. מדיניות הפרטיות בתחתית כל מסך. מחיקת חשבון: פונים למפעיל."),
    (r"איפה|איך|מסך|תפריט|רשימה|לקוחות|השבוע", ("home", "customers", "appointments"), (),
     "מסכים: בית, לקוחות (לשוניות לפי מצב וחיפוש), השבוע שלי (מה שאושר), פרופיל, איך זה עובד (בתפריט). אין באפליקציה: סליקה, חשבוניות מס, מלאי או עובדים; החשבון הסופי הוא סיכום ללקוח."),
]
ASKS_APP = re.compile(r"\?|^\s*ו?(איפה|איך|למה|מה זה|אפשר|האם|יש |כמה זמן|תיקח|קח אותי)|אי אפשר|לא מוצא|תסביר")
OVERVIEW = ("איפה|מסך", "שלב")  # the screens and the way a job goes: given when nothing fits the words well


def relevant(heard: str, screen: str) -> list[str]:
    """The screen's own line, and for a question about the app up to four entries that fit its words."""
    out = [f"{SCREENS[screen][0]}: {SCREENS[screen][1]}"] if screen in SCREENS else []
    if not ASKS_APP.search(heard or ""):
        return out
    hits = [(bool(re.search(rx, heard, re.I)) * 2 + (screen in screens), text) for rx, screens, _, text in ENTRIES]
    best = [text for score, text in sorted(hits, key=lambda h: -h[0]) if score >= 2][:4]
    if not best:
        best = [text for rx, _, _, text in ENTRIES if any(word in rx for word in OVERVIEW)]
    return out + best
