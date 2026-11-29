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
| GET / POST | `/work-orders/{id}/events` | ציר זמן, כולל `correction` |
| POST | `/work-orders/{id}/attachments` | multipart, סוג וגודל נבדקים |
| GET | `/attachments/{id}/url` | signed URL קצר |
| GET / POST | `/work-orders/{id}/agreements` | גרסה חדשה |
| GET / POST | `/work-orders/{id}/permissions` | |
| POST | `/permissions/{id}/revoke` | |
| GET / POST | `/work-orders/{id}/changes` | |
| PATCH | `/changes/{id}` | עריכה, יוצרת גרסה |
| POST | `/changes/{id}/apply-permission` | `{permission_id, version, scope_confirmed: true}` ← `{applied}` |
| POST | `/{agreements,permissions,changes}/{id}/submit` | שליחה לאישור לקוח |
| POST / DELETE | `/work-orders/{id}/portal-link` | יצירה (הטוקן מוחזר פעם אחת), ביטול |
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
| POST | `/portal/decisions` | `{type, id, version, decision}`. גרסה ישנה: 409 |

טוקן חסר, שגוי, פג או מבוטל: 404 זהה. rate limit: 429.

## כללי

`GET /health` בלי אימות. גישה לרשומה של אחר: 404, לא 403.
