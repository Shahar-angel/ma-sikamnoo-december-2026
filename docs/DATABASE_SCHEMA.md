# סכימת מסד הנתונים

המקור הוא [supabase/migrations](../supabase/migrations). 13 טבלאות, RLS בכולן.

| טבלה | תפקיד | הרשאות בעל מקצוע (שורות שלו) |
|---|---|---|
| profiles | פרופיל, `id` = auth.users | select, insert, update |
| customers | לקוחות | select, insert, update |
| work_orders | עבודות | select, insert, update |
| work_agreements | הסכם בגרסאות | select, insert, update |
| permissions | הרשאה מראש | select, insert, update |
| change_requests | בקשות שינוי | select, insert, update |
| work_events | ציר זמן | select, insert |
| approvals | החלטות לקוח | select בלבד |
| attachments | קבצים | select, insert, update |
| ai_tasks | פלט AI וטיוטות | select, insert, update |
| notifications | התראות | select, insert, update |
| **portal_tokens** | hash של קישורי פורטל | אין |
| **audit_log** | תיעוד פעולות | select בלבד |

`anon` בלי הרשאות. אין הרשאת DELETE לאף תפקיד של האפליקציה.

## כללים שהמסד אוכף

| כלל | מנגנון |
|---|---|
| שורה לא מצביעה על רשומה של בעלים אחר | מפתחות זרים מורכבים `(id, owner_id)` |
| רק הפורטל מאשר הסכם, הרשאה או שינוי | `binding_record_rules`, `change_request_rules` |
| עריכת בקשת שינוי: גרסה חדשה, ביטול אישור וכיסוי | `change_request_rules` |
| הסכם והרשאה קפואים אחרי טיוטה | `binding_record_rules` |
| אישור רק לגרסה נוכחית וממתינה, עם אירוע בציר הזמן | `apply_approval` |
| תקרה מצטברת, גם במקביל | `apply_preapproved_change` (נעילת שורה) |
| ציר זמן, אישורים ו-audit בלי עריכה או מחיקה | `reject_mutation` (גם ל-service_role) |
| אירוע עסקי תמיד גלוי ללקוח | check ב-`work_events` |
| הסכם מאושר אחד לעבודה | אינדקס ייחודי חלקי |

## תוספות מעבר לאפיון

- **טבלאות:** `portal_tokens` (סעיף 8), `audit_log` (סעיף 13).
- **`change_requests`:** `version`, `covered_by_permission_id`, `updated_at`. נדרש לשלמות גרסה ולתקרה המצטברת.
- **`permissions`:** `version`, `created_at`.
- **`approvals`:** `agreement_id`, `permission_id`. כדי לאשר גם הסכם והרשאה. בדיוק יעד אחד לשורה.
- **`work_events`:** `corrects_event_id`.
- **`work_orders.status`:** נתמכים שבעת הסטטוסים. מעברים נאכפים בבקאנד ב-P4.

## אחסון

Bucket פרטי `work-files`, נתיב `{owner_id}/{work_order_id}/{uuid}`, עד 25MB, תמונות, אודיו ו-PDF. אין עדכון או מחיקה: קבצים הם ראיה.

## בדיקות

`supabase/tests` מריץ את ה-migrations על Postgres מוטמע (PGlite) ותוקף אותם בכל תפקיד. `auth` ו-`storage` הם stubs, ולכן חובה להריץ שוב על פרויקט Supabase אמיתי.
