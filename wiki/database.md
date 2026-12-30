# מסד הנתונים

מקור: `docs/DATABASE_SCHEMA.md`, `supabase/migrations`. ראו גם [[decisions]], [[index]].

- 23 טבלאות, RLS בכולן. אין DELETE לתפקידי האפליקציה.
- אישורי לקוח נרשמים רק דרך הפורטל, לגרסה מדויקת. עריכה מבטלת אישור. כתיבה לפי עמודות; בקשה שהוכרעה קפואה. ראו [[security]].
- תקרה מצטברת נאכפת ב-`apply_preapproved_change`; ההיסטוריה append-only.
- כסף (סבב 1): כל סכום, מע"מ ותקרה מחושבים ונאכפים בטריגר `money_rules` וב-`apply_preapproved_change`. אישור אחד להסכם ולחריגה.
- פגישות (סבב 2): רק הלקוח מאשר; חצי שעה מצטברת מהמועד שאושר; היסטוריה שאי אפשר לזייף.
- תזכורות (סבב 3): תור בלי פרטים אישיים, שליחה פעם אחת לכל היותר.
- Google Calendar (סבב 4): אסימון מוצפן שלא נקרא מחוץ לשרת; תור כתיבה ליומן.
- חיפוש לקוחות (סבב 4ב): פונקציה אחת שבעל מקצוע מריץ, תחת RLS.
- פרופיל (7.12): `profiles.vat_mode` (`add`/`exempt`, ברירת מחדל `add`) הוא ברירת המחדל של תיבות המע"מ; מיגרציה `20261207100000_profile_vat_mode.sql`.
- איש קשר לנגישות (7.12): `profiles.a11y_contact_name/phone/email` (nullable, הטופס המלא מחייב), מיגרציה `20261207140000_profile_a11y_contact.sql`.
- 92 בדיקות על Postgres מוטמע, עם הרשאות ברירת המחדל של Supabase.
- הליבה נבדקה חיה על DEV; סבב 1 הוחל ואומתו בו הרשאות. סבב 1 נבדק חי. **לא נבדק:** מקביליות אמיתית.
- תיקוני Grok סבב 1 (13.12): מיגרציה `20261213090000_grok_fixes_1.sql`. (א) בדיקת `customer_updates.question` כתובה עם escape (`E' \t\r\n'`) ולא עם תווי בקרה מילוליים, כדי שצ'ק-אאוט CRLF ו-LF יבנו אותו מסד; `.gitattributes` מכריח `*.sql eol=lf`. (ב) `work_events`: אירוע `file` יכול להיות `internal` (עד כה רק `system`), וכך העלאת קובץ לא גלויה ללקוח אלא אם בעל המקצוע בחר (`show_to_customer`). אירועים עסקיים עדיין לא ניתנים להסתרה. 98 בדיקות מסד.

## 13.12.2026 (לא הוחל)
- `usage_counters` ו-`usage_hit`; `terms_acceptances` ו-`accept_terms`; `anonymise_customer` (מנקה פרטי לקוח, לא נוגע באישורים וסכומים) ועמודת `attachments.purged_at`.

## 17.12.2026 (לא הוחל) – סבב השלמה
- `20261217090000_completion_round.sql`: (א) check האתר ב-`profiles.website` נכתב מחדש ליניארית (אותו כלל, תווית ריקה נדחית); (ב) אינדקס `work_events_customer_news_idx` על `(owner_id, created_at desc) where created_by is null`, שמשרת את `/customer-news` (אירועים של לקוחות, החדש קודם) בלי למיין את כל ההיסטוריה; (ג) `claim_reminders` מחזירה גם `professional_name`, כדי שהתזכורת ללקוח תנקוב בבעל המקצוע וגם בעסק (הפונקציה נמחקת ונוצרת מחדש עם אותו גוף ואותן הרשאות). LF בלבד.

## 16.12.2026 (לא הוחל)
- `profiles.website` (http/https עם דומיין, עד 200 תווים) ו-`profiles.owner_email` (אנגלית בלבד, עד 254), nullable עם check; הרשאת insert/update ברמת עמודה למשתמש מחובר. RLS ללא שינוי. קובץ: `20261216090000_profile_website_email.sql` (LF בלבד).

## 18.12.2026 (לא הוחל) – הערות הבעלים
- `news_seen` (owner_id, event_id): הודעת בית שנפתחה. RLS של הבעלים; הכנסה רק על אירוע של אותו בעלים. בלי מפתח זר לאירוע (האירועים נוספים בלבד).
- `push_subscriptions`: מנוי התראות לכל דפדפן; endpoint רק https, `endpoint_hash` ייחודי. בעלים: קריאה, הכנסה, עדכון `disabled_at` בלבד. שירות: קריאה ועדכון בעלות/מפתחות/`disabled_at`. בלי מחיקה.
- `profiles.diagnosis_enabled`: ברירת המחדל עברה ל-false; בחירות שמורות לא משתנות.

## 30.12.2026 (לא הוחל) – הודעות אמיתיות

`20261230100000_messaging.sql`, תוספתית: `message_optouts`, `unsubscribe_tokens` (RLS, בלי הרשאות), `message_gate`, `unsubscribe`, `response_pushed`, `message_housekeeping`, `message_key_check` עם הטבלה `message_key` (ל-`service_role` בלבד), `finish_reminder` שמקבלת `skipped` ו-`defer`, ו-`anonymise_customer` שמבטלת הודעות בתור. בדיקות מסד: 114/114.

## 30.12.2026 (לא הוחל) – אימייל פגישה

`20261230110000_appointment_mail.sql`, תוספתית: סוג תזכורת `invite`, טריגר `appointment_invite`, פונקציה `reminder_calendar` (service_role בלבד). כתובת הלקוח היא `customers.email` הקיימת. בדיקות מסד: תור לאישור בלבד, גישה זרה נדחית, בלי כתובת לא נשלח, אנונימיזציה. ראו [[security]], [[log]].

## 30.12.2026 (לא הוחל) – הסוכן הקולי

`20261230120000_agent`: בחירת התראות בפרופיל, עניינים פתוחים ב-`ai_tasks` (גרסה, תפוגה), `voice_usage`, ניקוי בעת אנונימיזציה. ראו `docs/DATABASE_SCHEMA.md`.
