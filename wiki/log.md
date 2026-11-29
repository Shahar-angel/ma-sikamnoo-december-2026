# יומן

הוספה בלבד. חמש הרשומות האחרונות: `grep "^## \[" wiki/log.md | tail -5`

## [2026-11-29] docs | אפיון, שלבים ושלד
נכתבו `docs/`, `backend/SPEC.md`, `frontend/SPEC.md`, README. פתוח: אישור בעל המוצר.

## [2026-11-29] build | סכימת Supabase
שלושה migrations, seed ו-`supabase/tests`. 12/12 עברו. חסר: הרצה על פרויקט אמיתי. סקירת `security-review` לא רצה.

## [2026-11-29] decision | ריפו GitHub
מחיקת ה-POC נחסמה (חסרה הרשאת `delete_repo`). לפי הוראת בעל המוצר נוצר ריפו חדש `ma-sikamnoo-december-2026` ונדחפו `main` ו-`dev`.

## [2026-11-29] docs | קונספט UX
ארבעה מסכי מובייל, עותק מקומי מחוץ לריפו. לא נבדקו ויזואלית.

## [2026-11-29] docs | CLAUDE.md, wiki ודף מצב
נוצרו `CLAUDE.md`, `wiki/`, `docs/status.html` בענף `feature/claude-md`.

## [2026-11-29] decision | מיזוג feature/claude-md ל-dev
לפי הוראת בעל המוצר: הענף נדחף ומוזג ל-`dev`. `main` לא השתנה. רגרסיה לפני המיזוג: בדיקות מסד הנתונים 12/12. `security-review` לא רץ (שינוי של מסמכים ודף סטטי); פתוח לסגירת שלב 3.

## [2026-11-29] build | חסימה טכנית של קריאת קובצי סודות
`.claude/settings.json`, `.claude/hooks/`. ביצוע: תת-סוכן Sonnet. 3/3 בדיקות hook, 12/12 מסד נתונים, חסימה אומתה חי ב-Read, Bash ו-PowerShell. E2E לא רץ: אין אפליקציה.

## [2026-11-29] test | security-review
החסימה: אין ממצאים חמורים. הסכימה: ממצא גבוה וחמישה בינוניים, כולם שוחזרו. פתוח: תיקון לפי תוכנית שתאושר. פירוט ב-[[security]].

## [2026-11-29] decision | דחיפה והגנה על main
לפי הוראת בעל המוצר: `feature/block-env-reads` מוזג ל-`dev`; `main` מוגן (PR חובה גם למנהל, בלי דחיפה בכוח ומחיקה).

## [2026-11-29] build | תיקון פרצות הסכימה
`supabase/migrations/20261129205037_schema_hardening.sql`, בדיקות, `docs/DATABASE_SCHEMA.md`, `backend/SPEC.md`. ביצוע: תת-סוכן Sonnet. 22/22, ההתקפות המקוריות נחסמות, 14/14 שבירות נתפסות. סקירת אבטחה חוזרת: B1-B6 ו-N סגורים. לא נבדק: Supabase אמיתי, מקביליות. E2E לא רץ: אין אפליקציה.
