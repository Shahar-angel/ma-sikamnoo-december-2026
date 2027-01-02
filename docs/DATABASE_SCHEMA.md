# סכימת מסד הנתונים

המקור הוא [supabase/migrations](../supabase/migrations). 13 טבלאות, RLS בכולן.

| טבלה | תפקיד | הרשאות בעל מקצוע (שורות שלו, insert ו-update ברמת עמודה) |
|---|---|---|
| profiles | פרופיל, `id` = auth.users; `vat_mode` (`add` = עוסק מורשה, `exempt` = עוסק פטור; ברירת מחדל `add`) קובע את ברירת המחדל של כל תיבת מע"מ; `a11y_contact_name/phone/email` (איש קשר לנגישות, nullable, מופיע ללקוח בפורטל); `website` (כתובת האתר, http/https עם דומיין, עד 200 תווים, מופיעה ללקוח בפורטל כקישור) ו-`owner_email` (האימייל של בעל העסק, אנגלית בלבד, עד 254 תווים), שניהם nullable עם check במסד (מיגרציה 20261216090000, ה-RLS ללא שינוי) | select, insert, update |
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

insert ו-update ניתנים **לפי עמודות** בלבד: אין כתיבה ל-`id` (חוץ מ-`profiles` ב-insert), `created_at`, `updated_at`, `version`, `approved_at`, `opened_at`, `completed_at`, `covered_by_permission_id`, וגם לא ל-`owner_id`, `customer_id`, `storage_path` ב-update. התאריכים והגרסאות נקבעים במסד.

`anon` בלי הרשאות. אין הרשאת DELETE לאף תפקיד של האפליקציה.

## כללים שהמסד אוכף

| כלל | מנגנון |
|---|---|
| שורה לא מצביעה על רשומה של בעלים אחר | מפתחות זרים מורכבים `(id, owner_id)` |
| רק הפורטל מאשר הסכם, הרשאה או שינוי | `binding_record_rules`, `change_request_rules` |
| עריכת בקשת שינוי שטרם הוכרעה: גרסה חדשה וחזרה לטיוטה | `change_request_rules` |
| הסכם והרשאה קפואים אחרי טיוטה | `binding_record_rules` |
| אישור רק לגרסה נוכחית וממתינה, עם אירוע בציר הזמן | `apply_approval` |
| תקרה מצטברת, גם במקביל | `apply_preapproved_change` (נעילת שורה) |
| ציר זמן, אישורים ו-audit בלי עריכה או מחיקה | `reject_mutation` (גם ל-service_role) |
| אירוע עסקי תמיד גלוי ללקוח | check ב-`work_events` |
| הסכם מאושר אחד לעבודה | אינדקס ייחודי חלקי |
| בקשת שינוי שהוכרעה (אושרה, נדחתה, אושרה מראש, בוטלה) קפואה לכולם, צריך בקשה חדשה | `change_request_rules` |
| `opened_at` ו-`completed_at` נקבעים במסד לפי הסטטוס | `work_order_dates` |
| גרסת הסכם נקבעת במסד; בעל מקצוע רשאי למשוך הסכם ממתין (ממתין ל-superseded) | `agreement_version`, `binding_record_rules` |
| אישור הסכם ישן כשכבר אושר חדש ממנו נדחה; אישור חדש מחליף גם ישנים ממתינים | `apply_approval` (נעילת העבודה) |
| תמלול נקבע פעם אחת | `attachment_rules` |
| נתיב קובץ בדיוק `owner/work_order/uuid[.סיומת]`, גם ב-bucket | check ב-`attachments`, מדיניות `work_files_insert` |
| סכומים בלי NaN | checks |
| בעל מקצוע לא יכול לכתוב אירוע שמחקה אירוע הרשאה מראש | מדיניות insert ב-`work_events` |

## תוספות מעבר לאפיון

- **טבלאות:** `portal_tokens` (סעיף 8), `audit_log` (סעיף 13).
- **`change_requests`:** `version`, `covered_by_permission_id`, `updated_at`. נדרש לשלמות גרסה ולתקרה המצטברת.
- **`permissions`:** `version`, `created_at`.
- **`approvals`:** `agreement_id`, `permission_id`. כדי לאשר גם הסכם והרשאה. בדיוק יעד אחד לשורה. `snapshot` (jsonb): השורה שאושרה, פרטי הלקוח (שם, טלפון, כתובת) ופרטי העבודה (כותרת, תיאור, כתובת) ברגע ההחלטה. נקבע רק ב-`apply_approval`, מהשורות הנעולות, ועם `agreed_total` (הסכם מאושר + שינויים מאושרים ומאושרים מראש, לפני ההחלטה). הכנסת `approvals` חייבת לשאת `snapshot` עם מה שהלקוח ראה (`work_order {title, description, address}`, `customer {full_name, phone, address}`, `agreed_total` כטקסט מספרי); `apply_approval` נועל את העבודה, הלקוח והיעד, משווה, וכל פער או מפתח חסר הוא `P0001` (מיגרציה `approval_shown_check`). תיאור אירוע האישור כולל את הסכום.
- **`work_events`:** `corrects_event_id`.
- **`work_orders.status`:** נתמכים שבעת הסטטוסים. מעברים נאכפים בבקאנד ב-P4.

## אחסון

Bucket פרטי `work-files`, נתיב `{owner_id}/{work_order_id}/{uuid}` (אפשר סיומת של 1 עד 5 תווים קטנים, ובלי תווים אחרים), עד 25MB, תמונות, אודיו ו-PDF. אין עדכון או מחיקה: קבצים הם ראיה.

## בדיקות

`supabase/tests` מריץ את ה-migrations על Postgres מוטמע (PGlite) ותוקף אותם בכל תפקיד. `auth` ו-`storage` הם stubs, ולכן חובה להריץ שוב על פרויקט Supabase אמיתי.

## כסף (P4b סבב 1, migration `20261130150000_money`)

| | |
|---|---|
| `work_agreements`, `change_requests` | `items` (jsonb: kind, description, amount כמחרוזת או null), `net_amount`, `add_vat` נכתבים על ידי בעל המקצוע. `vat_rate`, `subtotal`, `vat_amount` והסכום הכולל מחושבים בטריגר `money_rules` בלבד |
| `work_agreements` | `is_estimate`, `has_unknown` (מחושב), `overrun_cap` בש"ח. פריט לא ידוע רק בהערכה |
| `permissions.agreement_id` | חריגה שנוצרה באישור הסכם. הסכם חדש מבטל את הקודמת; השימוש נספר לכל העבודה |
| `customer_updates` | עדכון לכל תוספת שחויבה בחריגה. "ראיתי" ושאלה פעם אחת, לא אישור |
| `app_settings`, `app_settings_history` | אחוז מע"מ, כתיבה למפעיל בלבד, היסטוריה append-only |

סכום יחיד ישן (`total_amount`, `additional_amount`) נתמך בלי מע"מ. `service_role` בלי DELETE ו-TRUNCATE, ומריץ רק את `apply_preapproved_change`.

## פגישות (P4b סבב 2, migration `20261130190000_appointments`)

| | |
|---|---|
| `appointments` | אבחון או עבודה. בעל המקצוע יוצר, משנה מועד ומבטל; רק הפורטל מגיב. הכתובת והעלות (אבחון בלבד) קפואות מרגע היצירה. כל שינוי מעלה גרסה. העלות לא נכנסת לסכום העבודה |
| מועד | דקות שלמות, בעתיד, עד שנתיים. איחור עד 30 דקות **מהמועד שהלקוח אישר** נשאר מאושר; כל שינוי אחר חוזר ל-`proposed` |
| `appointment_events` | היסטוריה append-only, שורה לכל גרסה, כולל מי ומה הוצג. נכתבת רק בטריגר `appointment_log` (`security definer`, לא ניתן להרצה) |
| `work_events` | סוג חדש `appointment`, נכתב רק במסד |

## תזכורות (P4b סבב 3, migration `20261130220000_reminders`)

| | |
|---|---|
| `reminders` | תור הודעות: נמען, ערוץ, סוג, זמן וסטטוס. **בלי כתובת, שם או טקסט.** נכתב רק בטריגר ובשתי הפונקציות |
| `appointment_reminder_prefs` | יום לפני, שעות לפני (ברירת מחדל 3). אין שורה פירושו ברירת מחדל |
| `claim_reminders`, `finish_reminder` | `security definer`, ל-`service_role` בלבד. בודקות שוב גרסה, סטטוס, שעות שקט וכפילות. תוצאה לא ידועה לא נשלחת שוב |

שעות שקט 21:00 עד 07:00 (ישראל): תזכורת עוברת ל-20:00 בערב שלפני. לקוח שלא הגיב אף פעם לפגישה לא מקבל הודעות. אימייל לבעל מקצוע רק אם אומת.

## הודעות אמיתיות (migration `20261230100000_messaging`, לא הוחלה)

| | |
|---|---|
| `message_optouts` | `(channel, dest_hash)`: מי ביקש להפסיק. HMAC תחת `MESSAGE_HASH_KEY`, בלי מספר או כתובת. נשמר גם אחרי אנונימיזציה |
| `unsubscribe_tokens` | sha256 של האסימון → ערוץ וגיבוב יעד. נמחק אחרי 90 יום (`message_housekeeping`) |
| `message_gate` | לפני כל שליחה אמיתית: תור תפוס, גרסה/ביטול/מחיקה (`stale`), הסרה, מכסות (בדיקה ואז ספירה), רישום האסימון |
| `anonymise_customer` | מבטלת גם את ההודעות שבתור |
| `message_key`, `message_key_check` | טביעת אצבע של `MESSAGE_HASH_KEY` (שורה אחת, `service_role` בלבד); מפתח אחר עוצר את השליחה |
| `unsubscribe`, `response_pushed` | דף ההסרה; התראה שנמסרה מבטלת את ההודעה לבעל המקצוע |
| `finish_reminder` | מקבלת גם `skipped` ו-`defer` (חזרה לתור למחר) |

לשתי הטבלאות RLS בלי מדיניות ובלי הרשאות לאף תפקיד; הפונקציות `security definer` ל-`service_role` בלבד.

## אימייל פגישה (migration `20261230110000_appointment_mail`, לא הוחלה)

- `reminders.kind` כולל גם `invite` (אימייל ללקוח בלבד). הטריגר `appointment_invite` מוסיף שורה כשפגישה עוברת ל-`confirmed`.
- `reminder_calendar(p_id)`: `security definer`, ל-`service_role` בלבד; פרטי הפגישה של שורת אימייל ללקוח שנתפסה (`sending`) בגרסה הנוכחית.
- כתובת הלקוח היא `customers.email` הקיימת (RLS לפי בעלים, נמחקת באנונימיזציה).

## Google Calendar (P4b סבב 4, migration `20261201090000_google_calendar`)

| | |
|---|---|
| `calendar_connections` | חיבור לבעל מקצוע: אסימון מוצפן (Fernet, קשור לבעלים), מזהה היומן, סטטוס. בעל המקצוע רואה רק סטטוס; האסימון לא נקרא מחוץ לשרת |
| `calendar_oauth_states` | state חד-פעמי (רק hash), קשור לבעלים, 10 דקות, PKCE |
| `calendar_jobs` | תור כתיבה ליומן: עדכון או מחיקה לכל גרסת פגישה, לכל היותר אחת ממתינה ואחת רצה לפגישה. בלי פרטים אישיים |
| פונקציות | 8 פונקציות `security definer` ל-`service_role` בלבד. בלי DELETE לאף תפקיד |

ידוע: שינוי שם או טלפון של לקוח לא מעדכן אירוע קיים; אירועים שנכתבו לפני ניתוק מלא נשארים ביומן הישן.

## חיפוש לקוחות (P4b סבב 4ב, migration `20261202120000_customer_search`)

`search_customers(p_q)`: `security invoker`, `search_path ''`, תווי `% _ \` נמלטים. **הפונקציה היחידה שבעל מקצוע מריץ**, תחת RLS, ולכן רואה רק את הלקוחות שלו.

## P4b – מתוכנן, טרם הוקם

| שינוי | תפקיד |
|---|---|

## עדכון 12.12.2026

מיגרציה `20261212100000_diagnosis_switch.sql`: העמודה `profiles.diagnosis_enabled boolean not null default true` (הרשאת insert/update לבעל הפרופיל), ועדכון `appointment_log()` כך שהיומן אומר "ביקור אבחון" / "ביקור לעבודה".

## migration `20261230120000_agent` (נשארת בקבצים; הגרסה הנוכחית לא משתמשת בחלק של השיחה)

המיגרציה כבר רצה על מסד DEV ולכן לא משתנה. מה שבשימוש: `profiles.notifications`. שאר מה שנוסף בה (עניינים פתוחים, `voice_usage`) נשאר ריק.

- `profiles.notifications` (כן / לא / עוד לא נשאל): בחירת ההתראות של החשבון. מי שכבר רשום להתראות מקבל "כן".
- עניינים פתוחים = שורות `ai_tasks` מסוג `agent`, עם `rev`, `expires_at` (7 ימים), `updated_at` ותקרת גודל. הבעלים מקושר ל-`auth.users` (הפרופיל הראשון נמלא בשיחה). RLS ללא שינוי.
- `voice_usage` (שניות לכל חודש למשתמש) ופונקציה `voice_seconds`, לשרת בלבד.
- `anonymise_customer` מנקה גם עניינים פתוחים של הלקוח.

## migration `20270104090000_diagnosis_default_off`

`profiles.diagnosis_enabled` ברירת מחדל `false`. שורות קיימות לא משתנות.
