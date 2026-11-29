# מסד הנתונים

מקור: `docs/DATABASE_SCHEMA.md`, `supabase/migrations`. ראו גם [[decisions]], [[index]].

- 13 טבלאות, RLS בכולן. אין DELETE לתפקידי האפליקציה.
- אישורי לקוח נרשמים רק דרך הפורטל, לגרסה מדויקת. עריכה מבטלת אישור. **יש עקיפה ידועה, ראו [[security]] B1.**
- תקרה מצטברת נאכפת ב-`apply_preapproved_change`; ההיסטוריה append-only.
- 12 בדיקות על Postgres מוטמע. שבירה מכוונת של 5 כללים נתפסת בכולם.
- **לא נבדק:** Supabase אמיתי (`auth` ו-`storage` הם stubs), `db advisors`, מקביליות אמיתית.
