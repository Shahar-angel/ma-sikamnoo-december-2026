# מסד הנתונים

מקור: `docs/DATABASE_SCHEMA.md`, `supabase/migrations`. ראו גם [[decisions]], [[index]].

- 13 טבלאות, RLS בכולן. אין DELETE לתפקידי האפליקציה.
- אישורי לקוח נרשמים רק דרך הפורטל, לגרסה מדויקת. עריכה מבטלת אישור. כתיבה לפי עמודות; בקשה שהוכרעה קפואה. ראו [[security]].
- תקרה מצטברת נאכפת ב-`apply_preapproved_change`; ההיסטוריה append-only.
- 22 בדיקות על Postgres מוטמע. שבירה מכוונת של 14 תיקונים נתפסת בכולם.
- **לא נבדק:** Supabase אמיתי (`auth` ו-`storage` הם stubs), `db advisors`, מקביליות אמיתית.
