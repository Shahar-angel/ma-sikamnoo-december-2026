# API

בסיס: `/api/v1`. JSON. שגיאה: `{"error": {"code": "...", "message": "הודעה בעברית"}}`, בלי פרטים פנימיים.

> **מתוכנן (נגישות, [ACCESSIBILITY.md](ACCESSIBILITY.md)):** `error.field` אופציונלי בשגיאות אימות (`validation_error`), עם שם השדה, כדי שהממשק יקשור את ההודעה לשדה ב-`aria-describedby`. כרגע (2.12.2026) `validation_error` מחזיר הודעה כללית בלבד ולא נתמך עדיין. ההודעות בעברית ספציפיות ואומרות מה לתקן.

## בעל מקצוע – `Authorization: Bearer <Supabase JWT>`

הרשמה וכניסה נעשות מול Supabase Auth מהדפדפן עם publishable key.

| שיטה | נתיב | תיאור |
|---|---|---|
| GET / PUT | `/profile` | פרופיל |
| GET / POST | `/customers` | רשימה, יצירה |
| GET / PATCH | `/customers/{id}` | |
| GET / POST | `/work-orders` | סינון לפי סטטוס |
| GET / PATCH | `/work-orders/{id}` | פרטים, סטטוס |
| GET / POST | `/work-orders/{id}/events` | ציר זמן כרונולוגי, `limit`/`offset`. בעל מקצוע לא יוצר `approval` או `customer_approved`; `internal` רק ל-`system` ול-`file`; `correction` דורש `corrects_event_id` מאותה עבודה |
| POST | `/work-orders/{id}/attachments` | multipart: `file`, `event_id` (אופציונלי; בלי `event_id` נוצר אירוע `file` **פנימי** (הלקוח לא רואה את הקובץ); `show_to_customer=true` יוצר אותו גלוי ללקוח). עד 25MB (413 תוך כדי קליטה), הסוג לפי תוכן הקובץ בלבד (415), שם הקובץ נשמר כמטא-דאטה מנוקה ולא בנתיב |
| GET | `/work-orders/{id}/attachments` | רשימת קבצים (`id, event_id, file_name, file_type, created_at`), `limit`/`offset` |
| GET | `/attachments/{id}/url` | `{url, expires_in}`, 120 שניות |
| GET / POST | `/work-orders/{id}/agreements` | גרסה חדשה |
| GET / POST | `/work-orders/{id}/permissions` | |
| POST | `/permissions/{id}/revoke` | |
| POST | `/agreements/{id}/withdraw` | ממתין ← superseded |
| GET | `/work-orders/{id}/summary` | `{agreed_total, pending_total, permissions[{permission_id, maximum, used, remaining}]}` |
| GET / POST | `/work-orders/{id}/changes` | |
| PATCH | `/changes/{id}` | עריכה, יוצרת גרסה |
| POST | `/changes/{id}/cancel` | טיוטה או ממתין ← `cancelled`, מותנה בסטטוס ובגרסה (409 `invalid_state` / `status_changed`) |
| POST | `/changes/{id}/apply-permission` | `{permission_id, version, scope_confirmed: true}` ← `{applied}` |
| POST | `/{agreements,permissions,changes}/{id}/submit` | `{version}`: טיוטה ← ממתין, מותנה בסטטוס ובגרסה, אחרת 409 |
| POST / DELETE | `/work-orders/{id}/portal-link` | יצירה ← `{url, expires_at}` (הטוקן מוחזר פעם אחת, קישורים קודמים ממשיכים לעבוד, רק לעבודה שאינה טיוטה; כאן בלבד נשלחת התראה לטלפון של הלקוח, אם משהו מחכה לתשובה), ביטול (כל הקישורים והעותק באפליקציית הלקוח) ← `{revoked}` |
| POST | `/work-orders/{id}/notifications` | `{type: portal_link\|completion}` ← `{notification_id, status: "manual_copy", destination, message, url, copy_text, expires_at}`. לא נשלח כלום; הטוקן וה-URL לא נשמרים ב-`notifications`, ב-audit או בלוגים; `destination` = טלפון הלקוח. `completion` רק לעבודה שהושלמה (409 `not_completed`) |
| POST | `/work-orders/{id}/complete` | סימון ידני, בעל מקצוע בלבד, מותנה בסטטוס. מותר מ-`open`, `awaiting_action`, `in_progress`. 409: `awaiting_customer_approval`, `pending_requests` (הסכם, הרשאה או שינוי ממתינים), `invalid_transition`, `status_changed`. `PATCH` עם `completed` נדחה (`invalid_transition`) |
| POST | `/work-orders/{id}/completion-summary` | `{text, ai_task_id?}` שבעל המקצוע אישר, רק לעבודה שהושלמה (409 `not_completed`). נוצר אירוע `completion_summary` (`professional_confirmed`, גלוי ללקוח); `ai_task_id` חייב להיות משימה שלו, `completed`, מסוג `completion_summary` של אותה עבודה (422), ומסומן `confirmed`. לא נשלח כלום |

## AI – כותב ל-`ai_tasks` בלבד

מנוע אחד מאחורי ממשק (`app/agents`): `AI_ENGINE=mock` (ברירת מחדל), כל פלט מסומן `"engine": "mock"`; ערך אחר מפיל את ההפעלה ("לא זמין עד שלב 6"). ה-mock לא ממציא מחיר: סכום מופיע רק אם הוא כתוב בטקסט הקלט. כל פלט עובר סכימה (Pydantic); פלט לא תקין ← `status: failed`, בלי תוצאה. ביטחון מתחת ל-0.5 ← `needs_clarification` עם `result.question` ובלי נתונים (לא מנחשים). כל פריט מסומן `source`: `original` / `ai_extracted` / `ai_inference`. טקסט קלט עד 5000 תווים, הערות עד 2000. הטקסט המלא לא נשמר ב-`ai_tasks`; נשמרים רק השדות שההצעה צריכה (למשל תיאור תוספת), והתאמות לקוח רק כ-`{id, full_name, address}` בלי טלפון. תשובה: `{id, task_type, work_order_id, status, confidence, result: {engine, question, data}, created_at}`.

| שיטה | נתיב | |
|---|---|---|
| POST | `/ai/transcribe-audio` | העלאה אחת (`multipart`, שדה `file`): webm, ogg, mp4/m4a או wav, עד 4MB (עד 120 שניות). סוג נקבע לפי התוכן והכותרת. ← `{text}` מתמלול OpenAI (`OPENAI_STT_MODEL`, ברירת מחדל `gpt-4o-mini-transcribe`, `language=he`, פרומפט עם מילות תחום). טקסט ריק = שקט, הדפדפן לא כותב אותו לשדה. מגבלת קצב כמו שאר ה-AI (`ai_limit`). בלי מפתח או `AI_ENGINE` שאינו openai: 503 `stt_unavailable`, והדפדפן חוזר לזיהוי שלו או להקלדה. 413 גדול מדי, 415 סוג לא נתמך, 502 `stt_failed`. ההקלטה והטקסט לא נשמרים ולא נרשמים ביומן, רק גודל וזמן |
| POST | `/ai/propose-work-order` | `{text}` ← הצעה (הקלטה: קודם `transcribe`) |
| POST | `/work-orders/{id}/ai/analyze` | חילוץ, חוסרים, סתירות, עבודה נוספת |
| POST | `/work-orders/{id}/ai/check-permission` | `{change_id, permission_id?}` ← הצעה `within_scope`/`outside_scope`/`unclear`; לא מחיל כלום |
| POST | `/work-orders/{id}/ai/draft` | `{kind: message\|approval_request\|completion_summary, notes?}`; `task_type` = `kind`. טיוטה בלבד, לא נשלחת |
| POST | `/attachments/{id}/transcribe` | הקלטה בלבד (422 `not_audio`). ב-mock: `needs_clarification` (תמלול אמיתי בשלב 6); לא כותב `transcription_text` |
| POST | `/ai/tasks/{id}/confirm`, `/dismiss` | החלטת בעל המקצוע. `confirm` רק מ-`completed`, רק מסמן; ל-`propose-work-order` מחזיר גם `prefill {title, description, address, customer_name, customer_phone, items[], add_vat}` לנתיב היצירה הרגיל (לא יוצר כלום). `dismiss` מ-`completed`/`needs_clarification`/`failed` |

## פורטל – `X-Portal-Token`

| שיטה | נתיב | |
|---|---|---|
| GET | `/portal` | עבודה, הסכם, שינויים, אירועים גלויים, קבצים, בקשות ממתינות |
| POST | `/portal/feedback` | `{text}` (עד 1000 תווים, פעם אחת לעבודה שהסתיימה; 409 `not_completed` / `already_sent`) ← `{recorded}`; `GET /portal` מחזיר גם `feedback`, `can_feedback` |
| GET | `/customer-news` | החלטות לקוחות שטרם סומנו כנקראו (לבעל המקצוע) ← `{items:[{id, created_at, text, customer_id, customer_name, work_order_id, kind, needs_action}]}` |
| POST | `/customer-news/seen` | `{up_to}` מסמן כנקרא עד הזמן הזה (עמודה `profiles.news_seen_at`) |
| POST | `/portal/decisions` | `{type, id, version, decision, view_hash}` ← `{type, id, decision, recorded}` |
| GET | `/portal/attachments/{id}/url` | `{url, expires_in}`, רק קבצים של אירוע גלוי ללקוח |

טוקן חסר, שגוי, פג או מבוטל: 404 זהה. rate limit לפי IP ולפי hash של הטוקן, לפני המסד: 429. הטוקן רק בכותרת.

`GET /portal` מחזיר רשימת שדות מפורשת: `work_order {title, description, address}`, `customer {full_name, phone, address}`, `agreed_total`, `agreements`, `permissions`, `changes` (בלי טיוטה, בוטל, הוחלף; ממתינים עם `awaiting_decision: true` ו-`view_hash`), `events` (רק גלויים, `author` = `system` כש-`created_by` ריק), `attachments`. `view_hash` הוא sha256 של מה שהוצג (תוכן, סכומים, גרסה, פרטי העבודה והלקוח, הסכום המוסכם). שגיאות החלטה (409): `already_decided`, `stale_version`, `view_changed`, `conflict` (הטריגר במסד).

## כללי

עמודים גדולים: שאילתות פורטל וסיכום מסננות לפי סטטוס בשאילתה, ממיינות בצורה יציבה (`created_at, id`) ועוברות עמוד אחרי עמוד (1000) עד סיום. מעל 10,000 שורות: 503 `too_many_rows`, לא סכום חלקי.

החלטת לקוח נשלחת למסד עם `snapshot` של מה שהוצג (`work_order`, `customer`, `agreed_total`); המסד משווה מול השורות הנעולות, ושינוי בין הקריאה להכנסה נדחה ב-409 `conflict`.

סכומים: Decimal עם עד שתי ספרות, בלי שלילי; מספרים ומחרוזות נקראים במדויק, NaN, Infinity, מעריך וגדול מדי נדחים (422). בפלט: מחרוזת `"100.00"`.

`POST /changes/{id}/apply-permission`: `scope_confirmed` חייב להיות `true` (בוליאני). `applied: false` לא משנה דבר. שגיאות: 404 (שורה לא גלויה), 422 `invalid_reference` (עבודות שונות), 409 `stale_version`.

כל תשובה תחת `/api/v1`: `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. גוף בקשה עד 1MB (העלאה: 25MB), אחרת 413. שגיאה לא צפויה: 500 `internal_error`.

`GET /health` בלי אימות. גישה לרשומה של אחר: 404, לא 403.

## כסף (P4b סבב 1)

- `POST /work-orders/{id}/agreements`: בדיוק אחד מ-`total_amount` (סכום סופי בלי מע"מ), `net_amount`, `items[]`. `add_vat` רק עם שני האחרונים; `is_estimate`, `overrun_cap` (ILS). `items`: `{kind: part|labor|other, description, amount|null}`, עד 50; `null` רק בהערכה.
- `POST /work-orders/{id}/changes`, `PATCH /changes/{id}`: `additional_amount`, `net_amount` או `items[]`, בלי סכום לא ידוע. `PATCH` למצב אחר מאפס את הקודם.
- תשובות כוללות `items`, `net_amount`, `add_vat`, `vat_rate`, `subtotal`, `vat_amount`, ובהסכם גם `is_estimate`, `has_unknown`, `overrun_cap`. הכול מחושב במסד. `PermissionOut.agreement_id`.
- `POST /changes/{id}/apply-permission` יוצר גם עדכון ללקוח.
- `GET /settings/vat` ← `{vat_rate}`. אין נתיב כתיבה.
- `GET /work-orders/{id}/updates`: עדכוני החריגה, צפייה ושאלה.
- `GET /portal`: גם `overrun {maximum, used, remaining}` או `null`, ו-`updates[]`. `view_hash` מכסה כל שורה, מע"מ ותקרה.
- `POST /portal/updates/{id}/seen` (חוזר בלי שינוי), אינו אישור. (`.../question` הוסר: 410.)

## פגישות (P4b סבב 2)

- `POST /work-orders/{id}/appointments` `{kind: diagnosis|work, starts_at, duration_minutes=60, note?, net_amount?, add_vat?}`; עלות רק לאבחון. `GET` מחזיר רשימה.
- `GET /appointments?from=&to=&include_cancelled=` (מסך "השבוע שלי"): `from` חובה עם אזור זמן, עד 92 יום, עם שם עבודה ולקוח, ו-`estimate` (`approved`/`pending`/`rejected`/`after_diagnosis`/`null`).
- `GET /customers/board`: `{groups, items}`: לכל לקוח קבוצה, שורת מצב, צעד הבא (`action`) ומזהים. ההחלטה ב-`services/nextstep.py`.
- `POST /portal/answer` `{decision: approve|decline, hash}`: תשובה אחת לכל מה שמחכה (אטומי, `answer_request`). `GET /work-orders/{id}/request`: מה מחכה. `POST /portal/email`. שאלה ומועד אחר מהלקוח: 410.
- `POST /appointments/{id}/reschedule` `{version, starts_at}`, `/cancel` `{version}`. התשובה כוללת `needs_customer_approval`. שגיאות: 409 `stale_version`, `status_changed`, `invalid_state`, `no_change`; 422 `invalid_time`.
- `GET /appointments/{id}/calendar.ics`, `GET /portal/appointments/{id}/calendar.ics`: UID קבוע, SEQUENCE לפי גרסה, תזכורות יום ו-3 שעות לפני, בלי סכומים.
- `POST /work-orders/{id}/appointments`: 422 `diagnosis_disabled` כשביקורי אבחון כבויים בפרופיל (השרת אוכף, לא רק המסך). `GET /appointments`: `from`/`to` בשנים 2000 עד 2100 בלבד (422 אחרת).
- `GET /portal`: גם `expires_at` (עד מתי הקישור בתוקף) ו-`bill.vat_by_rate[]` (שורת מע"מ לכל שיעור).
- `GET /portal`: גם `appointments[]` (עם `actions` ו-`view_hash`) ו-`professional {business_name, full_name, phone}`.
- `POST /portal/appointments/{id}/response` `{version, view_hash, response: confirm|decline|other_time, requested_starts_at?, note?, email?}`. אישור ביקור אינו אישור לעבודה. `email` רק עם `confirm` (אחרת 422) ונשמר רק כשללקוח אין כתובת. `GET /portal` מחזיר `has_email` בלבד. כש-`CUSTOMER_EMAIL` כבוי (ברירת המחדל) `email` שנשלח מתעלמים ממנו, והמסכים (לפי `customerEmail` ב-`/config.js`) לא מבקשים כתובת, לא את הכתובת.
- `GET /customers/{id}/summary` ו-`/history`: `customer` כולל `email`.

## תזכורות (P4b סבב 3)

- `GET /appointments/{id}/reminders` ← `{prefs, items[], copy_text}`. `copy_text` רק לפגישה מאושרת ועתידית.
- `PUT /appointments/{id}/reminders` `{day_before, hours_before: 1..23|null}`.
- סוג `invite`: אימייל ללקוח כשביקור מאושר, עם קובץ יומן; גם `changed` ו-`cancelled` באימייל ללקוח מצרפים קובץ (אותו UID, SEQUENCE עולה). בשליחה אמיתית בלבד.
- אין נתיב ששולח. `backend/run_reminders.py` הוא משימה מתוזמנת. `MESSAGING=simulated` (ברירת מחדל) או `live`.
- `POST /unsubscribe` `{token}` (22 תווים, בלי התחברות, מוגבל לפי IP) ← `{result: done|already}`; אסימון לא מוכר: 404. אין GET. לא מוחזר דבר על הנמען.

## Google Calendar (P4b סבב 4)

- `POST /calendar/google/start` ← `{auth_url}`; `POST /calendar/google/callback` `{code, state}` (דף ההפניה בפרונטאנד: `Referrer-Policy: no-referrer`, ומוחק `code` ו-`state` מהכתובת מיד).
- `status: "needs_reconnect"`: החיבור פג או בוטל; המסך מציג כפתור חיבור מחדש, והשינויים נכתבים אחרי החיבור.
- `GET /calendar/google` ← `{configured, connected, status, connected_at, last_error}`; `DELETE /calendar/google`: ניתוק, עובד גם כשהתכונה כבויה.
- בלי הגדרות: 503 `calendar_unavailable`. הסנכרון ב-`backend/run_calendar.py`, משימה מתוזמנת; אין נתיב שכותב ליומן.

## לקוחות וחשבון (P4b סבב 4ב)

- `GET /customers?q=`: חיפוש בשם, טלפון (כל צורת כתיבה) או כתובת, 2 עד 60 תווים, עד 10, פעילים קודם. דרך הפונקציה `search_customers` (invoker, תחת RLS), בלי מסנן מטקסט חופשי. בלי `q`: הרשימה הרגילה.
- `GET /customers/{id}/summary` ← `{customer, current_work{id,title,status,next_appointment,pending[],agreed_total}|null, previous_count}`. בלי סכומים של עבודות קודמות.
- `GET /work-orders/{id}/bill` ובפורטל `bill`: `{lines, vat, estimate_total, changes[{description,amount,basis,decided_at}], total, visit_fee, summary_text, partial}`. `total` = `agreed_total`; תוספות שנדחו או ממתינות מופיעות בלי סיכום; הביקור בנפרד.

## הסוכן הקולי (P4b סבב 5, הדמיה)

כל אחד מחזיר הצעה ב-`ai_tasks`; `confirm` מחזיר `prefill` שהוא בדיוק גוף הבקשה של הנתיב הרגיל, ולא כותב דבר מחייב. ההכרעות (התאמת לקוח, כלל 30 הדקות, בתוך החריגה) נעשות בשרת ולא במנוע. טקסט עד 2000.

- `/ai/propose-work-order` (מורחב): לקוח, בעיה, ביקור אבחון, `customer_matches` עד 3 ושאלה.
- `/ai/propose-work-order` (תיקוני סבב 2): `data` כולל גם `work` (ביקור עבודה: `starts_at`, `local`, בלי עלות), `items[]` (חלק/עבודה/אחר עם סכום), `add_vat`, `add_vat_source`. מחיר + מועד = `work` + הצעת מחיר בטיוטה (נוצרת בנתיב ההסכמים הקיים, `is_estimate`, לא מוגשת; הלקוח יאשר בפורטל, סבב 3); "אבחון" = `diagnosis`; מועד בלי מחיר ובלי "אבחון": שאלה אחת ("ביקור אבחון או מועד העבודה?", `needs_clarification`). האירוע הראשון בתיק נוצר בנתיב האירועים הקיים (`source_reference: opening`).
- `/work-orders/{id}/ai/estimate`: פריטים, מע"מ, חריגה, `when`.
- `/work-orders/{id}/ai/change`: תוספת ו-`within_overrun` / `needs_approval`.
- `/appointments/{id}/ai/reschedule`: מועד חדש ו-`stays_confirmed` / `needs_customer_approval`; ה-`prefill` כולל `appointment_id` שהפרונטאנד מסיר לפני השליחה.
- `/work-orders/{id}/ai/completion`: טיוטת סיכום.
- `/ai/lookup`: מועמדים ושאלה; `confirm` מקבל `{customer_id}` מתוך המועמדים בלבד.
- `/ai/propose-profile` (P5 סבב 2): `{text}` ← `profile`: `{full_name, business_name, phone}` (כל אחד `{value, source}`, `null` למה שלא נאמר) ושאלה אחת. `confirm` מחזיר `prefill` עם **השדות שנאמרו בלבד**, בגוף של `PUT /profile` (שהוא מחליף את כל השורה, ולכן הפרונטאנד ממזג לפרופיל השמור לפני השליחה). `task_type` = `profile` (טקסט חופשי במסד: בלי מיגרציה). דורש פרופיל קיים (`ai_tasks.owner_id` מפנה אליו): לשמירה הראשונה משתמשים בטופס.

## היסטוריה וסיכומים (סבב 4ג)

- `GET /customers/{id}/history?from=&to=&limit=&offset=`: עבודות מהחדשה, לכל אחת סכום מוסכם, ביקור בנפרד, שורת סיכום ומספר תוספות שאושרו; `totals {jobs, agreed_total_sum, visit_fees_sum}` לכל התקופה. `from` כולל, `to` לא כולל, עם אזור זמן, עד 10 שנים; עד 2,000 עבודות ללקוח (אחרת 422 `range_too_large`). רישום ב-audit בלי סכומים.
- `ai/lookup`: גם `intent` (status / history / period_sum / last_job) ו-`period {from, to}`. `confirm` מחזיר `{customer_id, view, from?, to?}`.

## P4b – מתוכנן, טרם מומש

| שיטה | נתיב | |
|---|---|---|
| POST | `/ai/propose-work-order` | הרחבה: הקלטה, שדות לקוח, התאמות אפשריות ללקוח קיים |
| POST | `/ai/reschedule` | הקלטה ← הצעת שינוי, לא מבצע |
| POST | `/work-orders/{id}/ai/completion-from-recording` | טיוטת סיכום מהקלטה |

## פתיחה עם מודל שפה, אישור ביקור ודף הבית (סבב 3, 5.12.2026)

- `/ai/propose-work-order`: עם `AI_ENGINE=openai` ההצעה נבנית מפלט של OpenAI (`OPENAI_MODEL`, ברירת מחדל `gpt-6.1-terra`) ומאומתת בשרת (טלפון ישראלי, מועד עתידי עד שנתיים, סכומים כ-Decimal; מקורות `ai_extracted` / `ai_inference`). הצורה זהה ל-mock. `data.ai_fallback: true` = ההבנה החכמה לא הייתה זמינה (אין מפתח, שגיאה, timeout, סירוב, פלט לא תקין) והמפענח הכללי ענה; המסך מציג הודעה קצרה. הטקסט והמפתח לא נכנסים ללוגים.
- `POST /ai/transcribe-audio` (multipart, שדה `file`; webm/ogg/mp4/m4a/wav, עד 4MB, 120 שניות) ← `{text}`. תמלול OpenAI (`gpt-4o-mini-transcribe`, עברית). דורש התחברות, באותה מגבלת קצב כמו שאר ה-AI. 503 `stt_unavailable` כשאין מפתח, 413, 415, 502 `stt_failed`. לא שומר ולא רושם את ההקלטה או הטקסט.
- `POST /ai/propose-visit` `{text}` ← משימה `visit` (`task_type` חופשי: בלי מיגרציה): `data {query, kind: diagnosis|work, starts_at, local, candidates[], question}`. `confirm` (עם `customer_id` כשיש כמה) מחזיר `prefill {customer_id, kind, starts_at}` לנתיב `POST /work-orders/{id}/appointments` של העבודה הנוכחית. לא יוצר כלום.
- `GET /customers`: כל פריט כולל `active_work_order {id, title, status, next_visit_at}` (העבודה החדשה שאינה סגורה; `next_visit_at` = הביקור העתידי הקרוב, ממתין או מאושר, או `null`); גם בחיפוש.
- `GET /customers/{id}/summary`: `next_appointment` כולל גם `id`. `GET /appointments`: כל פריט כולל `customer_id`.
- דף הלקוח `pages/portal.html#<token>` משתמש ב-`GET /portal` וב-`POST /portal/appointments/{id}/response`; קישור לא תקין או שפג: 404 אחיד; גרסה ישנה: 409.

## עדכון 12.12.2026

- `PUT /profile` ו-`GET /profile`: שדה `diagnosis_enabled` (בוליאני, ברירת מחדל true; חסר בבקשה = ללא שינוי).
- `POST /ai/transcribe-audio?long=true`: מודל ארוך (`OPENAI_STT_MODEL_LONG`, ברירת מחדל `gpt-4o-transcribe`) להקלטות עד 120 שניות; גודל מקסימלי 4MB; מגבלה 60 ליום למשתמש ו-2000 ליום כללית, ו-4 תמלולים במקביל (503 `stt_busy` כשמלא). טקסט עד 4000 תווים.
- `ProposeIn`/`VoiceIn`: טקסט עד 3000 תווים.
- `GET /portal`: לכל פגישת אבחון יש `fee` (net, vat_rate, total) גם לפני אישור הלקוח.

## סבב Grok 2 (13.12.2026)

- `GET /terms` ← `{version, accepted, accepted_at}`; `POST /terms` `{version}` (רק הגרסה הנוכחית, אחרת 409 `stale_version`) ← אותה צורה. הרישום במסד, בשעון המסד, פעם לגרסה.
- `GET /portal`: `customer` מכיל `full_name` ו-`address` בלבד (בלי טלפון); `expires_at` נחתך ל-14 יום אחרי סיום העבודה.
- מכסות יומיות: 429 `rate_limited` עם `Retry-After` כשנגמרה המכסה היומית (קריאות מודל: 200 למשתמש, 2000 לכולם; תמלול: 60 ו-2000).
- משימות AI שפונות למודל (OpenAI): `propose_work_order`, `visit`, `estimate`, `lookup`, `change`, `reschedule`, `completion`. לכל אחת נשלח רק הטקסט החופשי (ובהערכה ובתוספת גם התשובות הקודמות) והזמן הנוכחי; ראו [DEPLOYMENT.md](DEPLOYMENT.md).

## עדכון 16.12.2026 (סבב סיום)

- `PUT /profile` ו-`GET /profile`: שדות חדשים `website` (כתובת http או https בלבד, עד 200 תווים, "example.co.il" מתקבל ומקבל `https://`; `javascript:` ודומיו נדחים ב-422) ו-`owner_email` (אנגלית בלבד). בשניהם: מפתח שלא נשלח = ללא שינוי, `null` שנשלח = מחיקה. גם `a11y_contact_email` ו-`owner_email` נדחים ב-422 אם יש בהם תו שאינו ASCII.
- `POST /ai/field-text`: `kind: email` מקבל אנגלית בלבד ("shahar at gmail dot com" ← `shahar@gmail.com`), וכל דבר אחר ← `value: ""` (השדה לא מתמלא). `kind: profile` (שם, שם עסק, טלפון) ו-`kind: person` (שם וטלפון) מחזירים `fields` עם החלקים שנאמרו בלבד. שתי הקבוצות נקראות בעזרת המודל (נספר במכסה היומית של ה-AI) ובכשל או במכסה גמורה בכללים; ללא שמירה. שאר ה-`kind` ללא מודל.
- `POST /ai/transcribe-audio?lang=en`: תמלול באנגלית לשדה האימייל (ברירת מחדל `he`).
- `kind: datetime` ב-`/ai/field-text` (ובפתיחה): התאריך מזוהה גם כ"ב-20 לחודש", "בעשרים בדצמבר", "בשלישי", "יום ג'", "עוד יומיים"; מספר היום בתאריך אינו נקרא יותר כשעה.
- `GET /portal`: `professional.website`; `work_order.in_progress`; לכל הצעה `revised` (true כשקדמה לה הצעה שהלקוח דחה); בפגישה, `actions` מלא (`confirm`, `decline`) רק בגרסה שעוד לא נענתה. אחרי תשובה (אישור או דחייה) `actions` ריק ו-`POST /portal/appointments/{id}/response` מחזיר 409 `invalid_state`; הצעה חדשה של מועד היא גרסה חדשה.

## הסוכן הקולי (30.12.2026, ניסיוני)

כולם עם JWT של בעל מקצוע. כש-`LIVE_VOICE` כבוי: 404.

| נתיב | גוף | תשובה |
|---|---|---|
| `POST /ai/voice/session` | `{sdp}` (הצעת WebRTC, שמע בלבד, עד 32KB) | 201 `{id, sdp, max_seconds}`. 409 `live_starting`, 422, 429 (מכסה יומית, `live_month`), 502, 503 |
| `DELETE /ai/voice/session/{id}` | | 204; רק שיחה שלכם נסגרת |
| `POST /agent/turn` | `{request_id, transcript[{who,text}], screen, ids, cards[{id,rev}], start}` | `{say, cards[], navigate, after, done, fallback, items[]}`. אותו `request_id` מחזיר אותה תשובה |
| `POST /agent/approve` | `{id, rev}` (לחיצה על כרטיס) | `{say, done, page, after, items}`. 409 על גרסה ישנה; חזרה על אותה לחיצה לא שומרת פעמיים |
| `GET /agent/items` | | `{items[{id,rev,title,missing,status}], cards[]}` |
| `POST /agent/items/{id}/drop` | `{rev}` | `{dropped}` |
| `POST /agent/card/{id}` | `{rev, fields}` (תיקון ביד) | `{card}`; אותם כללי בדיקה של הטפסים |
| `POST /agent/approve` – 409 `card_changed` | אם הנתונים זזו מאז שהכרטיס הוצג | שום דבר לא נשלח; הכרטיס מתעדכן (`rev` חדש) ומוצג לאישור מחדש |

`/config.js` כולל `live: {maxSeconds}` רק כשהתכונה פעילה.
