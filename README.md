# מה סיכמנו

תיעוד עבודה וניהול הסכמות לבעלי מקצוע עצמאיים: מה סוכם, מה השתנה, מה אושר ומה בוצע.

**מצב:** אפיון מאושר ועיצוב "דף עבודה". מסד נתונים ובקאנד (ליבה, כסף, פגישות) נבדקו מקומית ומול Supabase DEV. תזכורות בהדמיה, נבדקו מקומית. אין עדיין מסכים. ההתקדמות ב-[docs/PHASES.md](docs/PHASES.md).

| תיקייה | תוכן |
|---|---|
| [frontend](frontend/SPEC.md) | אפיון ושלד פרונטאנד |
| [backend](backend/SPEC.md) | אפיון, קוד ובדיקות הבקאנד |
| supabase | migrations, seed ובדיקות |
| docs | [PRD](docs/PRD.md) · [ארכיטקטורה](docs/ARCHITECTURE.md) · [סכימה](docs/DATABASE_SCHEMA.md) · [API](docs/API_SPEC.md) · [פריסה](docs/DEPLOYMENT.md) · [UX](docs/UX.md) |

## בדיקות מסד הנתונים

```bash
cd supabase/tests
npm ci
npm test
```

נדרש Node. אין צורך ב-Docker.

## הרצת הבקאנד

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt   # Linux/Mac: .venv/bin/pip
.venv/Scripts/python -m pytest                      # בדיקות, בלי רשת
```

הרצה מקומית: מעתיקים את `backend/.env.example` לקובץ סביבה מקומי (לא נכנס ל-git), ממלאים אותו, ומעבירים ל-uvicorn. אין ספריית dotenv, הקריאה היא רק דרך `--env-file`:

```bash
.venv/Scripts/python -m uvicorn app.main:create_app --factory --env-file <קובץ-הסביבה-המקומי> --port 8000
```

חובה: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`. `ALLOWED_ORIGINS` רשימה מופרדת בפסיקים (בלי `*`). אופציונלי: `TRUST_PROXY=true` רק מאחורי proxy שמוסיף `X-Forwarded-For`, ו-`RATE_LIMIT_PER_MINUTE` (ברירת מחדל 120). בדיקה: `GET /health`. ה-API תחת `/api/v1`.

`AI_ENGINE` ברירת מחדל `mock` (פלט מסומן `"engine": "mock"`); כל ערך אחר מפיל את ההפעלה עד שלב 6. `PORTAL_BASE_URL` נדרש ליצירת קישורי פורטל.

בדיקה חיה מול פרויקט Supabase אמיתי (אופציונלית, נדלגת כברירת מחדל; רק פרויקט DEV; יוצרת שני משתמשי ניסיון דרך Auth admin, בלי אימיילים):

```bash
cd backend
.venv/Scripts/python run_live_tests.py [נתיב-קובץ-הסביבה]   # הסקריפט טוען את הקובץ בעצמו, מדפיס רק שמות משתנים חסרים
```

## ענפים

`dev` לפיתוח. `main` לפרודקשן, רק דרך Pull Request. סודות במשתני סביבה בלבד, לפי `backend/.env.example`.

## זיכרון הפרויקט

תיקיית [wiki](wiki/index.md). לעדכון אוטומטי בכל commit, פעם אחת בכל עותק: `git config core.hooksPath .githooks`.
