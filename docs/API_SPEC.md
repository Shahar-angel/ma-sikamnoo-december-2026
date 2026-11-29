# API

בסיס: `/api/v1`. JSON. שגיאה: `{"error": {"code": "...", "message": "הודעה בעברית"}}`, בלי פרטים פנימיים.

## בעל מקצוע – `Authorization: Bearer <Supabase JWT>`

הרשמה וכניסה נעשות מול Supabase Auth מהדפדפן עם publishable key.

| שיטה | נתיב | תיאור |
|---|---|---|
| GET / PUT | `/profile` | פרופיל |
| GET / POST | `/customers` | רשימה, יצירה |
| GET / PATCH | `/customers/{id}` | |
| GET / POST | `/work-orders` | סינון לפי סטטוס |
| GET / PATCH | `/work-orders/{id}` | פרטים, סטטוס |
| GET / POST | `/work-orders/{id}/events` | ציר זמן כרונולוגי, `limit`/`offset`. בעל מקצוע לא יוצר `approval` או `customer_approved`; `internal` רק ל-`system`; `correction` דורש `corrects_event_id` מאותה עבודה |
| POST | `/work-orders/{id}/attachments` | multipart: `file`, `event_id` (אופציונלי). עד 25MB (413 תוך כדי קליטה), הסוג לפי תוכן הקובץ בלבד (415), שם הקובץ נשמר כמטא-דאטה מנוקה ולא בנתיב |
| GET | `/attachments/{id}/url` | `{url, expires_in}`, 120 שניות |
| GET / POST | `/work-orders/{id}/agreements` | גרסה חדשה |
| GET / POST | `/work-orders/{id}/permissions` | |
| POST | `/permissions/{id}/revoke` | |
| POST | `/agreements/{id}/withdraw` | ממתין ← superseded |
| GET | `/work-orders/{id}/summary` | `{agreed_total, pending_total, permissions[{permission_id, maximum, used, remaining}]}` |
| GET / POST | `/work-orders/{id}/changes` | |
| PATCH | `/changes/{id}` | עריכה, יוצרת גרסה |
| POST | `/changes/{id}/apply-permission` | `{permission_id, version, scope_confirmed: true}` ← `{applied}` |
| POST | `/{agreements,permissions,changes}/{id}/submit` | `{version}`: טיוטה ← ממתין, מותנה בסטטוס ובגרסה, אחרת 409 |
| POST / DELETE | `/work-orders/{id}/portal-link` | יצירה ← `{url, expires_at}` (הטוקן מוחזר פעם אחת, קישור קודם מבוטל, רק לעבודה שאינה טיוטה), ביטול ← `{revoked}` |
| POST | `/work-orders/{id}/notifications` | קישור להעתקה ידנית |
| POST | `/work-orders/{id}/complete` | סימון ידני |
| POST | `/work-orders/{id}/completion-summary` | `{text}` שבעל המקצוע אישר |

## AI – כותב ל-`ai_tasks` בלבד

| שיטה | נתיב | |
|---|---|---|
| POST | `/ai/propose-work-order` | טקסט או הקלטה ← הצעה |
| POST | `/work-orders/{id}/ai/analyze` | חילוץ, חוסרים, סתירות, עבודה נוספת |
| POST | `/work-orders/{id}/ai/check-permission` | הצעה: בתוך ההיקף? |
| POST | `/work-orders/{id}/ai/draft` | `message`, `approval_request`, `completion_summary` |
| POST | `/attachments/{id}/transcribe` | |
| POST | `/ai/tasks/{id}/confirm`, `/dismiss` | החלטת בעל המקצוע |

## פורטל – `X-Portal-Token`

| שיטה | נתיב | |
|---|---|---|
| GET | `/portal` | עבודה, הסכם, שינויים, אירועים גלויים, קבצים, בקשות ממתינות |
| POST | `/portal/decisions` | `{type, id, version, decision, view_hash}` ← `{type, id, decision, recorded}` |
| GET | `/portal/attachments/{id}/url` | `{url, expires_in}`, רק קבצים של אירוע גלוי ללקוח |

טוקן חסר, שגוי, פג או מבוטל: 404 זהה. rate limit לפי IP ולפי hash של הטוקן, לפני המסד: 429. הטוקן רק בכותרת.

`GET /portal` מחזיר רשימת שדות מפורשת: `work_order {title, description, address}`, `customer {full_name, phone, address}`, `agreed_total`, `agreements`, `permissions`, `changes` (בלי טיוטה, בוטל, הוחלף; ממתינים עם `awaiting_decision: true` ו-`view_hash`), `events` (רק גלויים, `author` = `system` כש-`created_by` ריק), `attachments`. `view_hash` הוא sha256 של מה שהוצג (תוכן, סכומים, גרסה, פרטי העבודה והלקוח, הסכום המוסכם). שגיאות החלטה (409): `already_decided`, `stale_version`, `view_changed`, `conflict` (הטריגר במסד).

## כללי

סכומים: Decimal עם עד שתי ספרות, בלי שלילי; מספרים ומחרוזות נקראים במדויק, NaN, Infinity, מעריך וגדול מדי נדחים (422). בפלט: מחרוזת `"100.00"`.

`POST /changes/{id}/apply-permission`: `scope_confirmed` חייב להיות `true` (בוליאני). `applied: false` לא משנה דבר. שגיאות: 404 (שורה לא גלויה), 422 `invalid_reference` (עבודות שונות), 409 `stale_version`.

כל תשובה תחת `/api/v1`: `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. גוף בקשה עד 1MB (העלאה: 25MB), אחרת 413. שגיאה לא צפויה: 500 `internal_error`.

`GET /health` בלי אימות. גישה לרשומה של אחר: 404, לא 403.
