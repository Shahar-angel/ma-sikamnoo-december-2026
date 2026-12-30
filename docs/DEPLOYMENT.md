# פריסה

> שני פרויקטי Supabase הוקמו וחוברו ל-GitHub. ב-Railway פועל פרויקט `ma-sikamnoo` (סביבת `dev` פעילה; `production` טרם). אין קבצי תצורה של Railway בריפו, לפי האפיון: ההגדרות במשתני הסביבה ובלוח של Railway.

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
| dev | `dev` | `app` (שרת אחד), שלוש משימות מתוזמנות |
| production | `main` | אותו דבר, בהמשך |

**שירות אחד** מגיש את ה-API ואת הדפים על אותו מקור. נבנה מה-`Dockerfile` שבשורש (Python 3.14, התקנה עם `--require-hashes` מ-`backend/requirements.txt`) ומופעל ב-`python serve.py` (מקשיב על `0.0.0.0:$PORT`). בדיקת תקינות: `/health`. ב-image רק `backend/app`, `serve.py`, `run_local.py` ושלוש המשימות; אין בו את `run_live_tests.py`.

**משימות מתוזמנות** (שירותי Cron נפרדים באותו פרויקט, אותו image, אותם משתני סביבה; נוצרים ב-Railway, לא בריפו):

| שירות | פקודת הפעלה | תזמון | מה עושה |
|---|---|---|---|
| reminders | `python run_reminders.py` | כל 5 דקות | שולח תזכורות פגישה (מדומה עד `MESSAGING=live`; ראו "שליחת הודעות אמיתית"). משתנים משלו, לא של app |
| calendar | `python run_calendar.py` | כל 5 דקות | כותב אירועים ליומן Google. בלי הגדרות Google: מדפיס "not configured" ויוצא |
| purge | `python run_purge.py` | פעם ביום | מוחק הקלטות ותמונות ישנות מהאחסון. **כבוי** (יוצא מיד) עד שמוגדר `RETENTION_FILES_DAYS` |

**לוגים והתראות.** הלוגים הם שורות JSON ב-stdout (`level`, `msg`; בלי תוכן הודעות ובלי traceback). ב-Railway להגדיר: ניטור זמינות על `/health`, והתראה על שורות עם `"level": "ERROR"` ועל כישלון של משימה מתוזמנת.

## הרשמה בהזמנה בלבד

אין הרשמה פומבית: אין דף הרשמה, וב-Supabase Auth ההרשמה כבויה. בעל המוצר מזמין כל בעל מקצוע:

1. Supabase Dashboard ← הפרויקט ← Authentication ← Sign In / Providers ← כיבוי **Allow new users to sign up** (ב-`dev` בוצע בקובץ התצורה המקומי `supabase/config.toml`: `enable_signup = false`; את ההגדרה בענן מחילים ידנית בלוח, כי Auth אינו נפרס מ-GitHub).
2. Authentication ← Users ← **Invite user** ← האימייל של בעל המקצוע.
3. בעל המקצוע מקבל מייל, לוחץ, מגיע ל-`login.html` ובוחר סיסמה (הקישור מגיע עם `type=invite`). בכניסה הראשונה הוא מאשר את מדיניות הפרטיות, ואז ממלא את הפרופיל.
4. ב-Authentication ← URL Configuration: להוסיף את כתובת האפליקציה (`.../pages/login.html`) ל-Redirect URLs, אחרת קישור ההזמנה והאיפוס לא יחזרו לאפליקציה.
5. **ב-PROD**: אותו כיבוי של ההרשמה לפני שהפרויקט נפתח, ואימות אימייל פעיל. אין seed.

### משתני סביבה

| משתנה | שירות | סודי |
|---|---|---|
| `SUPABASE_URL` | app ומשימות | לא |
| `SUPABASE_PUBLISHABLE_KEY` | app | לא |
| `SUPABASE_SECRET_KEY` | app ומשימות | **כן** |
| `OPENAI_API_KEY` | app | **כן** |
| `OPENAI_MODEL` | app | לא. שם מודל תקין, ברירת מחדל `gpt-6.1-terra` (מחליף את `gpt-5-mini` שהוכרז כמיושן; אם הערך הישן מוגדר ב-Railway, לשנות או למחוק). `AI_ENGINE=openai` + `OPENAI_API_KEY`. בלי מפתח, או בכל שגיאה: המפענח הכללי עונה |
| `OPENAI_STT_MODEL`, `OPENAI_STT_MODEL_LONG` | app | לא. תמלול קצר (`gpt-4o-mini-transcribe`) וארוך (`gpt-4o-transcribe`) |
| `ALLOWED_ORIGINS`, `PORTAL_BASE_URL` | app | לא. `PORTAL_BASE_URL` = כתובת האתר כולל `/pages` (הקישור: `<base>/portal.html#<token>`) |
| `ALLOWED_HOSTS`, `RAILWAY_PUBLIC_DOMAIN` | app | לא. הדומיינים שהשרת עונה להם (Railway מגדיר את השני); כותרת Host אחרת נדחית |
| `TRUST_PROXY` | app | לא. `serve.py` מגדיר `true` כברירת מחדל: כתובת הלקוח נלקחת מהערך הימני ב-`X-Forwarded-For` (זה שה-proxy של Railway הוסיף). לא להגדיר `false` בענן |
| `PORTAL_TOKEN_DAYS` (30) | app | לא. אחרי סיום עבודה הקישור נחתך ל-14 יום |
| `ENV` | app | לא. `production` רק בהשקה מסחרית: אז `serve.py` מסרב לעלות אם חסרה אחת מהבאות |
| `A11Y_COORDINATOR_NAME`, `A11Y_COORDINATOR_EMAIL`, `A11Y_COORDINATOR_PHONE` | app | לא (ציבורי בהצהרה). רכז הנגישות של המפעיל. עד ההשקה נשארים ריקים וההצהרה מציגה מציין מקום מסומן |
| `A11Y_AUDIT_DATE`, `A11Y_UPDATED_DATE`, `A11Y_RESPONSE_DAYS` (14) | app | לא. תאריך הבדיקה המקצועית, תאריך עדכון ההצהרה וזמן המענה בימים |
| `OPERATOR_NAME`, `OPERATOR_EMAIL` | app | לא. שם המפעיל ואימייל לענייני פרטיות, במדיניות הפרטיות |
| `VAPID_PUBLIC_KEY`, `VAPID_SUBJECT` | app | לא (המפתח הציבורי נשלח לדפדפן). התראות לטלפון (Web Push). כולם ריקים: ההתראות כבויות והשאר עובד. `VAPID_SUBJECT` הוא `mailto:כתובת` או כתובת https |
| `VAPID_PRIVATE_KEY` | app | **כן, סוד.** המפתח הפרטי של ההתראות. מייצרים זוג עם `python backend/tools/gen_vapid.py --show-private`, מגדרים ישר ב-Railway, ולא מדביקים בשום מקום. מפתח חדש מנתק את כל המכשירים הרשומים (צריך לכבות ולהדליק את המתג מחדש) |
| `RETENTION_FILES_DAYS` | משימת purge | לא. ריק או 0: כבוי. מספר חיובי: הקלטות ותמונות ישנות מכך נמחקות מהאחסון |
| `API_BASE_URL` | frontend | לא (לא בשימוש כשהשרת מגיש את הדפים) |

הפרטים האישיים של הרכז והמפעיל נכנסים רק כאן, לא לריפו הציבורי. ערכים שונים לכל סביבה. `main` מוגן: merge רק אחרי בדיקות על dev.

### מה יוצא לצד שלישי

| שירות | מקום | מה נשלח | מתי |
|---|---|---|---|
| Supabase | פרנקפורט | כל הנתונים (מסד, התחברות, קבצים) | תמיד |
| Railway | לפי אזור הפרויקט | התעבורה והלוגים של השרת (בלי תוכן הודעות) | תמיד |
| OpenAI | ארה"ב | **תמלול:** קובץ ההקלטה (לא נשמר). **שבע משימות הבנה** (פתיחה, ביקור, הערכה, חיפוש, תוספת, שינוי מועד, סיכום סיום): הטקסט החופשי שנאמר או הוקלד, שעשוי לכלול שם, טלפון וכתובת של לקוח, ובהערכה ובתוספת גם התשובות הקודמות באותה שיחה, והתאריך והשעה בישראל. לא נשלחים מזהים, סכומים מהמסד או נתונים שלא נאמרו | בלחיצה על מיקרופון או שליחת משפט, עם `AI_ENGINE=openai` ומפתח |
| Google (זיהוי דיבור של הדפדפן) | לפי הדפדפן | האודיו, לפי מדיניות הדפדפן (בכרום: שירות של גוגל) | רק כשהתמלול בשרת לא זמין |
| Google Calendar | גוגל | כותרת, זמן ומקום של פגישה | רק אם בעל המקצוע חיבר יומן |
| TextMe | ישראל | מספר הטלפון וטקסט ההודעה (שמות, מועד, טלפון העסק) | רק עם `MESSAGING=live` |
| Resend | ארה"ב | כתובת האימייל וטקסט ההודעה | רק עם `MESSAGING=live` |

מדיניות הפרטיות (`frontend/pages/privacy.html`) מפרטת אותם ללקוחות ולבעלי המקצוע. היא **טיוטה לבדיקת עורך דין**, ובה מציינים מקום לשם המפעיל ולתקופות השמירה.

### עלות ומכסות

מכסות יומיות במסד (לא מתאפסות בפריסה): 200 קריאות מודל למשתמש ו-2000 לכולם; 60 תמלולים למשתמש ו-2000 לכולם. מעבר ← 429. אם המסד לא עונה לבדיקת המכסה, מכסות הזיכרון ממשיכות להגן.

### הרצה מקומית (סבב מסכים 1)

`backend/run_local.py`, מתיקיית `backend` עם python של ה-venv: API ודפים באותו מקור על `127.0.0.1:8080`. מסרב לכל פרויקט שאינו DEV. `/config.js` נבנה בשרת מ-`SUPABASE_URL` ו-`SUPABASE_PUBLISHABLE_KEY` בלבד, בלי המפתח הסודי. ב-P7 (הגשה בענן) `config.js` ייווצר בבנייה מאותם משתנים (`API_BASE_URL` במקום `/api/v1`), והכותרות שב-`mount_frontend` יעברו לשרת הסטטי. כדי שקישור איפוס סיסמה מהמייל יעבוד, צריך להוסיף את כתובת האפליקציה ל-Redirect URLs ב-Supabase Auth (טרם הוגדר).

כותרות הדפים (CSP, `nosniff`, `Referrer-Policy`) ו-`TrustedHostMiddleware` (רק `127.0.0.1`/`localhost`) הם של `run_local.py` בלבד; גם ל-API נוספות שם `nosniff`, `X-Frame-Options: DENY` ו-`frame-ancestors 'none'`. ה-API בייצור מוגדר בנפרד: יש להגדיר אותן (ו-allowed hosts) בשכבת ההגשה ב-P7.

### שליחת הודעות אמיתית (TextMe ו-Resend)

נבנה (30.12.2026), לא הופעל: המיגרציה `20261230100000_messaging.sql` לא הוחלה, ואף קריאה לא נעשתה לספק אמיתי. **השער נאכף בקוד ובמסד:**

- `MESSAGING=live` בלי `MESSAGING_ALLOWLIST` ובלי `MESSAGING_OPEN=true`: ההפעלה נעצרת. כל עוד `MESSAGING_OPEN` אינו `true` נשלח רק לנמענים ברשימה; השאר נרשמים "דולגה".
- מכסות (מונים במסד): 20 לפגישה (לתמיד), 6 ליעד ליום, 60 לבעל מקצוע ליום, 300 לכולם ליום. מה שנדחה לא צורך מכסה. מעבר: דולגה. **חוץ ממכסת בעל המקצוע והמכסה הכללית:** ההודעה נדחית ל-07:00 למחרת אם הביקור עדיין אחרי זה (אחרת דולגה), ותזכורת של יום לפני מדולגת אם תזכורת השעות כבר תגיע עד אז. במכסה הכללית גם שורת `ERROR` ומונה `cap_global`.
- הסרה: בכל הודעה ללקוח קישור `<PORTAL_BASE_URL>/stop.html#<token>` (באימייל גם `List-Unsubscribe`). ההסרה לפי ערוץ ונמען, **מכל בעלי המקצוע**; GET לא מסיר. במסד רק HMAC של היעד תחת `MESSAGE_HASH_KEY`. קישור עובד 90 יום (הרצת התזכורות מוחקת אסימונים ישנים).
- **לעורך הדין:** רשומת ההסרה (HMAC של מספר או כתובת) **נשמרת גם אחרי מחיקת פרטי הלקוח** (`anonymise_customer`), בכוונה, כדי שלא יקבל שוב הודעה.
- טלפון של בעל מקצוע לא אומת: **אין SMS לבעל מקצוע** (`phone_unverified`); הוא מקבל אימייל והתראה. אימות טלפון יבטל את ההגבלה.
- אנונימיזציה מבטלת את ההודעות בתור; לפני שליחה המסד בודק שוב גרסה, ביטול ומחיקה. בהרצה אמיתית נתפסות 10 שורות בכל פעם.
- בשמות בתוך הודעה אמיתית נמחקים רצפי 5 ספרות ומעלה (גם מפוזרים ברווחים או באותיות בודדות), קודים עם כוכבית ונקודות בין תווים.
- שורת הטלפון של בעל המקצוע לא נכנסת להודעה אמיתית (טקסט חופשי שלא אומת). אימות טלפון יחזיר אותה. קישור ההסרה נשאר.
- בהרצה האמיתית הראשונה נשמרת במסד טביעת אצבע של `MESSAGE_HASH_KEY`. מפתח אחר: לא נשלח כלום, שורת `ERROR` וקוד יציאה 1.
- ערוץ בלי הגדרות: כבוי, ההודעה "דולגה" (לא "נשלחה" ולא "הדמיה").
- כישלון לא ברור (ניתוק אחרי שליחה, 5xx, תשובה לא קריאה): לא נשלח שוב. ל-SMS בדיקה אחת בדוח המסירה של TextMe.
- תשובת לקוח לבעל המקצוע: התראה לטלפון; אם לא נמסרה, אימייל.

| משתנה (שירות reminders בלבד) | סוד | הערה |
|---|---|---|
| `MESSAGING` | לא | `live`. ריק: הדמיה. בשירות app להשאיר ריק |
| `CUSTOMER_EMAIL` | לא | **בשירות app**: `on` יחד עם `MESSAGING=live` בתזכורות. ריק: כבוי |
| `MESSAGING_ALLOWLIST` | פרטי | טלפונים ואימיילים מופרדים בפסיק, לניסוי |
| `MESSAGING_OPEN` | לא | `true` רק אחרי ניסוי ואישור משפטי |
| `TEXTME_USERNAME`, `TEXTME_TOKEN`, `TEXTME_SOURCE` | **TOKEN** | שלושתם או אף אחד. `SOURCE` = שולח מאומת, עד 11 ספרות או אותיות באנגלית |
| `RESEND_API_KEY`, `EMAIL_FROM` | **KEY** | שניהם או אף אחד. דומיין מאומת ב-Resend. `כתובת` או `שם <כתובת>` |
| `PORTAL_BASE_URL` | לא | חובה, עד 90 תווים (אחרת הקישור לא נכנס ל-SMS אחד) |
| `MESSAGE_HASH_KEY` | **סוד** | חובה, 32 תווים אקראיים ומעלה, בשירות reminders בלבד. **לא להחליף:** החלפה מבטלת את כל ההסרות |
| `MESSAGING_OWNER_DAILY_CAP`, `MESSAGING_GLOBAL_DAILY_CAP` | לא | ריק: 60 ו-300 |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY` | **SECRET** | |

משימה מתוזמנת: `python run_reminders.py` כל 5 דקות, מופע אחד. לשירות זה לא נדרשים `OPENAI_API_KEY`, `VAPID_PRIVATE_KEY`, `TOKEN_ENCRYPTION_KEY` או `GOOGLE_*`.

**לפני `MESSAGING_OPEN=true`:** ייעוץ משפטי (חוק התקשורת/ספאם, פרטיות; נוסח ההסרה ומדיניות הפרטיות), טלפון מאומת לבעל המקצוע, ואימות אימייל ב-Supabase. זו הנחה פתוחה: הנוסח לא נבדק בידי עורך דין.

### שער חובה: הצהרת נגישות

לפני עלייה לאוויר: דף `accessibility.html` חי וקישור אליו בתחתית כל דף (גם בפורטל), עם פרטי רכז הנגישות (שם, אימייל, טלפון), זמן מענה, תאריך בדיקה אחרון ומגבלות ידועות. הפרטים מוזנים בפריסה בלבד, לא בריפו הציבורי. מומלצת בדיקה מקצועית של מורשה נגישות. ראו [ACCESSIBILITY.md](ACCESSIBILITY.md).

### Google Calendar

הגדרות: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (סודי), `GOOGLE_REDIRECT_URI` (דף בפרונטאנד, https; http רק ל-localhost), `TOKEN_ENCRYPTION_KEY` (סודי, מפתח Fernet; כמה מופרדים בפסיק לסבב). כולן ריקות: התכונה כבויה. חלקיות: ההפעלה נעצרת. ב-Google Cloud: להפעיל Calendar API, לקוח מסוג Web application, הרשאה אחת `https://www.googleapis.com/auth/calendar.app.created`, מצב Testing עם משתמשי ניסיון (אסימון פג אחרי 7 ימים) עד אימות. `run_calendar.py` כמשימה מתוזמנת; ריצה עד 4 דקות. צעדי הקונסול, טקסטים ואימות: [GOOGLE_VERIFICATION.md](GOOGLE_VERIFICATION.md).

### אימייל פגישה ללקוח (30.12.2026)

נשלח מהמשימה `run_reminders.py`, בשער הרגיל, כש-`MESSAGING=live` ו-Resend מוגדר. **`CUSTOMER_EMAIL`** (בשירות app, לא סודי; ריק = כבוי, `on` = פעיל, כל ערך אחר עוצר את ההפעלה): רק כשהוא `on` המסכים מבקשים אימייל מלקוח והשרת מקבל אותו מהפורטל. מדליקים אותו יחד עם `MESSAGING=live` במשימת התזכורות, ולא לפני כן. דורש את המיגרציה `20261230110000_appointment_mail.sql` **לפני** פריסת הקוד (הקוד קורא לפונקציה `reminder_calendar`). קובץ היומן הוא צירוף (`METHOD:PUBLISH`) ולא זימון עם אישור או דחייה, כי תשובת הלקוח הייתה נשלחת לכתובת שולח שלא נקראת. לפני פתיחה לכולם: לבדוק ברשימה המותרת איך הקובץ נפתח ב-Gmail, ב-Apple Mail וב-Outlook, כולל עדכון וביטול.

### P4b – מתוכנן

משימה מתוזמנת לתזכורות (כל כמה דקות, מופע אחד), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (סודי), `TOKEN_ENCRYPTION_KEY` (סודי), ומפתחות TextMe ו-Resend (סודיים). TextMe: חבילה מראש, `external_id` לכל הודעה, מצב בדיקה ב-API. Resend: דורש דומיין מאומת. מסך ההסכמה של Google עשוי לדרוש אימות לפני שימוש ציבורי; ייבדק לפני המימוש.


## דמו חי (GitHub Pages)

תיק עבודות: הפרונטאנד האמיתי עם דמיה של ה-API בתוך הדפדפן (`demo/`), בכתובת `https://shahar-angel.github.io/ma-sikamnoo-december-2026/`. בלי שרת, בלי מפתחות, בלי סודות, והנתונים בדויים.

- בנייה ובדיקה מקומית: `cd tools/a11y && npm ci`, ואז `cd demo && npm run demo:build && npm run demo:test` (הפלט ב-`_site/`, ו-`demo/build.mjs` מקבל `--base=` לתת-הנתיב של Pages). הבדיקה עוברת את הזרימה, בודקת שאין שגיאות קונסול או בקשות שנכשלו, מריצה axe, ושומרת את תמונות ה-README ב-`docs/images/demo-*.png`.
- `.github/workflows/demo.yml` רץ ב-push ל-`dev` ול-`main` ובהפעלה ידנית: בונה, מריץ את הבדיקה, ורק אם עברה מפרסם. דמו שבור לא עולה.
- הגדרה חד-פעמית (GitHub, ידנית): Settings > Pages > Build and deployment > Source = GitHub Actions; Settings > Environments > github-pages > Deployment branches: לאפשר גם את `dev` (ו-`main`).
- ה-hook `pre-commit` בונה מחדש ובודק את הדמו כשקובץ ב-`frontend/` או ב-`demo/` נכנס ל-commit, ומעדכן את התמונות ואת הקטע `AUTO:demo` ב-README. בלי Chrome הוא מדלג בהודעה ואינו מכשיל את ה-commit.
- מה ב-`frontend/` משתנה בבנייה: רק קידומת תת-הנתיב על נתיבים מוחלטים (`/pages/...`). שום לוגיקה לא נוגעים בה.
