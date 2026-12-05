# פריסה

> שני פרויקטי Supabase הוקמו וחוברו ל-GitHub. Railway לא הוקם. אין קבצי תצורה של Railway, לפי האפיון.

## GitHub

ריפו ציבורי: `ma-sikamnoo-december-2026`. השם שונה מהאפיון (`ma-sikamnoo`) כי הוא תפוס על ידי ריפו ה-POC.

פיתוח ב-`dev`. ל-`main` רק דרך Pull Request.

## Supabase

שני פרויקטים נפרדים באותו ארגון, במסלול החינמי (מגבלה: שני פרויקטים), פרנקפורט, Postgres 17:

| פרויקט | ref | ענף GitHub |
|---|---|---|
| `ma-sikamnoo-dev` | `pajomwwlmijtmqqgpjzk` | `dev` |
| `ma-sikamnoo-main` | `aychxsyqkeqfldkhqngc` | `main` |

חיבור GitHub פעיל בשניהם (Working directory `.`, Deploy to production, בלי Automatic branching): מיזוג לענף מחיל migrations חדשים (הוכח ב-30.11.2026 עם `20261130220000` בשני הפרויקטים). Auth ו-seed לא נפרסים. לא מחילים ידנית.

 ב-CLI v3 פקודות רצות מקומית אלא אם מוסיפים `--remote`.

גיבוי ידני, אם החיבור לא עובד:

1. `supabase login` עם חשבון שיש לו ארגון, ואז `supabase link --project-ref <REF>` (של MAIN: מעותק נפרד של `main`)
2. `supabase db push --remote --dry-run`, לקרוא, ואז `supabase db push --remote`
3. `supabase db advisors --help` והרצה על הפרויקט
4. DEV בלבד: ליצור את המשתמש `dev@example.test` ולהריץ את `supabase/seed.sql`
5. PROD: רק אחרי ש-DEV נבדק. בלי seed, עם אימות אימייל פעיל

## Railway – פרויקט `ma-sikamnoo`

| סביבה | ענף | שירותים |
|---|---|---|
| dev | `dev` | frontend, backend |
| production | `main` | frontend, backend |

| | backend | frontend |
|---|---|---|
| Root directory | `/backend` | `/frontend` |
| Build | התקנה מ-`requirements.txt` | יצירת `js/config.js` ממשתני הסביבה |
| Start | `uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT` | שרת קבצים סטטי |
| Health check | `/health` | `/` |
| Watch paths | `/backend/**` | `/frontend/**` |

שיטת ההגשה הסטטית ופקודת ה-build של frontend ייקבעו וייבדקו ב-P7. סדר: Supabase, backend, frontend, ואז עדכון `ALLOWED_ORIGINS`.

### הרצה מקומית (סבב מסכים 1)

`backend/run_local.py`, מתיקיית `backend` עם python של ה-venv: API ודפים באותו מקור על `127.0.0.1:8080`. מסרב לכל פרויקט שאינו DEV. `/config.js` נבנה בשרת מ-`SUPABASE_URL` ו-`SUPABASE_PUBLISHABLE_KEY` בלבד, בלי המפתח הסודי. ב-P7 (הגשה בענן) `config.js` ייווצר בבנייה מאותם משתנים (`API_BASE_URL` במקום `/api/v1`), והכותרות שב-`mount_frontend` יעברו לשרת הסטטי. כדי שקישור איפוס סיסמה מהמייל יעבוד, צריך להוסיף את כתובת האפליקציה ל-Redirect URLs ב-Supabase Auth (טרם הוגדר).

כותרות הדפים (CSP, `nosniff`, `Referrer-Policy`) ו-`TrustedHostMiddleware` (רק `127.0.0.1`/`localhost`) הם של `run_local.py` בלבד; גם ל-API נוספות שם `nosniff`, `X-Frame-Options: DENY` ו-`frame-ancestors 'none'`. ה-API בייצור מוגדר בנפרד: יש להגדיר אותן (ו-allowed hosts) בשכבת ההגשה ב-P7.

### משתני סביבה

| משתנה | שירות | סודי |
|---|---|---|
| `SUPABASE_URL` | שניהם | לא |
| `SUPABASE_PUBLISHABLE_KEY` | שניהם | לא |
| `SUPABASE_SECRET_KEY` | backend בלבד | **כן** |
| `OPENAI_API_KEY`, `ELEVENLABS_API_KEY` | backend | **כן** |
| `OPENAI_MODEL` | backend | לא. שם מודל תקין (ברירת מחדל `gpt-5-nano`, הזול ברשימת ה-SDK). `AI_ENGINE=openai` + `OPENAI_API_KEY`. בלי מפתח, או בכל שגיאה: המפענח הכללי עונה |
| `ALLOWED_ORIGINS`, `PORTAL_BASE_URL` | backend | לא. `PORTAL_BASE_URL` = כתובת האתר כולל `/pages` (הקישור: `<base>/portal.html#<token>`) |
| `PORTAL_TOKEN_DAYS` (30) | backend | לא |
| `API_BASE_URL` | frontend | לא |

ערכים שונים לכל סביבה. `main` מוגן: merge רק אחרי בדיקות על dev.

### שער חובה לפני ספק הודעות אמיתי

מכסה לפגישה, לנמען ולבעל מקצוע; טלפון מאומת של בעל המקצוע; אימות אימייל פעיל ב-Supabase; רשימת הסרה; רשימת נמענים מותרת בבדיקות; ייעוץ משפטי. הערה ב-`messaging.get_sender`.

### שער חובה: הצהרת נגישות

לפני עלייה לאוויר: דף `accessibility.html` חי וקישור אליו בתחתית כל דף (גם בפורטל), עם פרטי רכז הנגישות (שם, אימייל, טלפון), זמן מענה, תאריך בדיקה אחרון ומגבלות ידועות. הפרטים מוזנים בפריסה בלבד, לא בריפו הציבורי. מומלצת בדיקה מקצועית של מורשה נגישות. ראו [ACCESSIBILITY.md](ACCESSIBILITY.md).

### Google Calendar

הגדרות: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (סודי), `GOOGLE_REDIRECT_URI` (דף בפרונטאנד, https; http רק ל-localhost), `TOKEN_ENCRYPTION_KEY` (סודי, מפתח Fernet; כמה מופרדים בפסיק לסבב). כולן ריקות: התכונה כבויה. חלקיות: ההפעלה נעצרת. ב-Google Cloud: להפעיל Calendar API, לקוח מסוג Web application, הרשאה אחת `https://www.googleapis.com/auth/calendar.app.created`, מצב Testing עם משתמשי ניסיון (אסימון פג אחרי 7 ימים) עד אימות. `run_calendar.py` כמשימה מתוזמנת; ריצה עד 4 דקות.

### P4b – מתוכנן

משימה מתוזמנת לתזכורות (כל כמה דקות, מופע אחד), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (סודי), `TOKEN_ENCRYPTION_KEY` (סודי), ומפתחות TextMe ו-Resend (סודיים). TextMe: חבילה מראש, `external_id` לכל הודעה, מצב בדיקה ב-API. Resend: דורש דומיין מאומת. מסך ההסכמה של Google עשוי לדרוש אימות לפני שימוש ציבורי; ייבדק לפני המימוש.
