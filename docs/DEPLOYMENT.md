# פריסה

> Supabase ו-Railway לא הוקמו. אין קבצי תצורה של Railway, לפי האפיון.

## GitHub

ריפו ציבורי: `ma-sikamnoo-december-2026`. השם שונה מהאפיון (`ma-sikamnoo`) כי הוא תפוס על ידי ריפו ה-POC.

פיתוח ב-`dev`. ל-`main` רק דרך Pull Request.

## Supabase

שני פרויקטים נפרדים: `ma-sikamnoo-dev`, `ma-sikamnoo-prod`. אזור קרוב לישראל, Postgres 17. ב-CLI v3 פקודות רצות מקומית אלא אם מוסיפים `--remote`.

1. `supabase login` עם חשבון שיש לו ארגון, ואז `supabase link --project-ref <DEV_REF>`
2. `supabase db push --remote --dry-run`, לקרוא, ואז `supabase db push --remote`
3. `supabase db advisors --help` והרצה על הפרויקט
4. DEV בלבד: ליצור את המשתמש `dev@example.test` ולהריץ את `supabase/seed.sql`
5. PROD: רק אחרי ש-DEV נבדק. בלי seed, עם אימות אימייל פעיל

## Railway – פרויקט `ma-sikamnoo`

| סביבה | ענף | שירותים |
|---|---|---|
| dev | `dev` | frontend, backend |
| production | `main` | frontend, backend |

| | backend | frontend |
|---|---|---|
| Root directory | `/backend` | `/frontend` |
| Build | התקנה מ-`requirements.txt` | יצירת `js/config.js` ממשתני הסביבה |
| Start | `uvicorn app.main:create_app --factory --host 0.0.0.0 --port $PORT` | שרת קבצים סטטי |
| Health check | `/health` | `/` |
| Watch paths | `/backend/**` | `/frontend/**` |

שיטת ההגשה הסטטית ופקודת ה-build של frontend ייקבעו וייבדקו ב-P7. סדר: Supabase, backend, frontend, ואז עדכון `ALLOWED_ORIGINS`.

### משתני סביבה

| משתנה | שירות | סודי |
|---|---|---|
| `SUPABASE_URL` | שניהם | לא |
| `SUPABASE_PUBLISHABLE_KEY` | שניהם | לא |
| `SUPABASE_SECRET_KEY` | backend בלבד | **כן** |
| `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY` | backend | **כן** |
| `CLAUDE_MODEL` | backend | לא |
| `ALLOWED_ORIGINS`, `PORTAL_BASE_URL` | backend | לא |
| `PORTAL_TOKEN_DAYS` (30) | backend | לא |
| `API_BASE_URL` | frontend | לא |

ערכים שונים לכל סביבה. `main` מוגן: merge רק אחרי בדיקות על dev.

### P4b – מתוכנן

משימה מתוזמנת לתזכורות (כל כמה דקות, מופע אחד), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (סודי), `TOKEN_ENCRYPTION_KEY` (סודי), ומפתחות ספקי ה-SMS והאימייל שייבחרו (סודיים). מסך ההסכמה של Google עשוי לדרוש אימות לפני שימוש ציבורי; ייבדק לפני המימוש.
