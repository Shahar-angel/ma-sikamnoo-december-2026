<div dir="rtl" align="center">

# מה סיכמנו

### מה סוכם, מה השתנה, מה אושר ומה בוצע – בלי ויכוחים

![status](https://img.shields.io/badge/status-engine%20ready%20%7C%20screens%20in%20progress-orange)
<!-- AUTO:badge -->
![tests](https://img.shields.io/badge/test%20functions-668-brightgreen)
<!-- /AUTO:badge -->
![stack](https://img.shields.io/badge/stack-FastAPI%20%C2%B7%20Supabase%20Postgres%20%C2%B7%20vanilla%20JS-0b6e4f)
![RTL](https://img.shields.io/badge/UI-Hebrew%20RTL-5b3fa0)
![a11y](https://img.shields.io/badge/accessibility-WCAG%202.1%20AA%20target-1d2730)
![ai](https://img.shields.io/badge/AI-mock%20for%20now-lightgrey)

</div>

<div dir="rtl">

## ▶️ [לחצו כאן לנסות את הדמו](https://shahar-angel.github.io/ma-sikamnoo-december-2026/)

**Live demo:** [try the app in your browser, no sign-up](https://shahar-angel.github.io/ma-sikamnoo-december-2026/) – a voice-first agreements app for independent tradespeople (Hebrew, RTL), with fake data and fixed AI answers.

<!-- AUTO:demo -->
עודכן לאחרונה: 2026-12-14 · גרסת האפליקציה בדמו: `a4cc41e`

<p align="center">
<img src="docs/images/demo-landing.png" width="180" alt="דף הדמו">
<img src="docs/images/demo-home.png" width="180" alt="הבית: ביקורי היום וחדש מהלקוחות">
<img src="docs/images/demo-ai-card.png" width="180" alt="כרטיס &quot;הסוכן הבין&quot;">
<img src="docs/images/demo-customer-card.png" width="180" alt="כרטיס הלקוח וקו השלבים">
<img src="docs/images/demo-portal-estimate.png" width="180" alt="הלקוח רואה הצעת מחיר ומאשר">
<img src="docs/images/demo-final-bill.png" width="180" alt="החשבון הסופי אצל הלקוח">
</p>
<!-- /AUTO:demo -->

**מה ההבדל בין הדמו למערכת האמיתית?**

- **המסכים הם הקוד האמיתי.** הדמו מריץ את הפרונטאנד של הריפו כמו שהוא. רק השרת מוחלף בדמיה בתוך הדפדפן (`demo/`), ולכן שום דבר לא נשלח ולא נשמר בשרת.
- **נתונים בדויים בלבד** (שמות, טלפונים, כתובות), והמצב נשאר בלשונית עד שסוגרים אותה או לוחצים "להתחיל מחדש".
- **בינה מלאכותית:** תשובות קבועות, בלי מודל חי, בלי תמלול ובלי עלות. במקום הקלטה מוצג "בדמו – הקלידו", וההקלדה עובדת תמיד.
- **וואטסאפ לא נפתח:** מוצגת ההודעה שהייתה נשלחת ללקוח, עם הקישור האישי שלו.
- **מסלול מצומצם:** פתיחת עבודה, הצעת מחיר, אישור הלקוח וסיום עם חשבון סופי. כל השאר מציג "בדמו לא זמין".
- **במערכת האמיתית:** חשבון לכל בעל מקצוע ב-Supabase Auth, מסד נתונים עם הרשאות לפי שורה, בקאנד FastAPI, תמלול קולי ובינה מלאכותית, ושליחה אמיתית בוואטסאפ.

</div>

<div dir="rtl">

## למי ולמה

**הכאב:** בעל מקצוע עצמאי (אינסטלטור, חשמלאי, מיזוג, שיפוצים) מסכם מחיר בטלפון, בעבודה צץ משהו נוסף, ובסוף כל צד זוכר אחרת מה סוכם ומתי. כך נולדים ויכוחים על מחיר, על תוספות ועל מועדים.

**הפתרון:** מקור אמת אחד, שקוף וכרונולוגי לכל עבודה: מה סוכם, מה אובחן, מה הוצע, מה אושר, מה השתנה ומה בוצע. בעל המקצוע **מדבר**, המערכת מציעה, הוא מאשר, והלקוח מאשר בקישור אישי בלי להתקין כלום.

- **בעלי מקצוע עצמאיים:** חשבון אחד לאדם. הקלטה היא הכפתור הראשי, ההקלדה משנית.
- **הלקוחות שלהם:** פורטל בעברית RTL בקישור אישי. רואים רק את מה שנוגע אליהם ומאשרים גרסה מדויקת.
- זה לא CRM. הערך הוא עקביות בין ההסכם המקורי, השינויים, האישורים והביצוע.

## איך זה עובד

הסיפור לדוגמה (נתונים בדיוניים): יוסי, אינסטלטור, ודנה, לקוחה. הביקור לאבחון (118 ש"ח) נחשב בנפרד מהעבודה.

```mermaid
sequenceDiagram
    actor Y as יוסי (בעל מקצוע)
    participant A as סוכן קולי
    participant S as מערכת
    actor D as דנה (לקוחה)
    Y->>A: מקליט: דנה כהן, נזילה מתחת לכיור, אבחון מחר
    A->>Y: הצעה: לקוחה ועבודה חדשות. עוד לא אושר
    Y->>S: מאשר
    S->>D: קישור אישי
    D->>S: מאשרת הערכה 354 ש"ח, וחריגה קטנה עד 100 בלי לשאול שוב
    Note over Y,D: אישור אחד להערכה ולחריגה, קשור לגרסה שהוצגה
    Y->>S: חריגה 59 ש"ח, בתוך התקרה
    S->>D: עדכון בלי עצירה, סך הכול 413
    Y->>S: תוספת גדולה 177 ש"ח
    S->>D: בקשת אישור
    D->>S: מאשרת
    Y->>S: מדווח שהעבודה הסתיימה
    S->>D: חשבון מפורט 354 ועוד 59 ועוד 177 הם 590, ביקור 118 בנפרד
```

**פגישות:** פגישה עוברת גרסאות, והלקוח מאשר כל גרסה. איחור של עד 30 דקות מהמועד שהלקוח אישר נשאר מאושר; הקדמה או איחור גדול חוזרים לאישור.

```mermaid
stateDiagram-v2
    direction LR
    state "הוצעה (proposed)" as P
    state "אושרה (confirmed)" as C
    state "נדחתה (declined)" as X
    state "התבקש שינוי (change_requested)" as R
    state "בוטלה (cancelled)" as B
    [*] --> P
    P --> C: הלקוח מאשר
    P --> X: הלקוח דוחה
    P --> R: הלקוח מבקש מועד אחר
    R --> P: מועד חדש בגרסה חדשה
    C --> C: איחור עד 30 דקות
    C --> P: הקדמה או איחור גדול
    C --> B: ביטול
    P --> B: ביטול
```

**בקשת שינוי:** שינוי שמכוסה בחריגה מוסכמת (עד התקרה המצטברת לעבודה) נרשם כ"מאושר מראש" והלקוח מקבל עדכון. מעבר לתקרה נפתחת בקשת אישור רגילה.

```mermaid
flowchart LR
    T["טיוטה"] --> Q{"בתוך החריגה<br/>המוסכמת?"}
    Q -- "כן, בעל המקצוע אישר" --> PA["מאושר מראש<br/>ועדכון ללקוח"]
    Q -- "לא" --> W["ממתינה לאישור"]
    W -- "הלקוח מאשר גרסה" --> OK["מאושרת"]
    W -- "הלקוח דוחה" --> NO["נדחתה"]
    W -- "בעל המקצוע מבטל" --> CA["בוטלה"]
```

### שלבי העבודה ומתג ביקורי האבחון

בפרופיל יש הגדרה **ביקורי אבחון** (ברירת מחדל: פעיל). היא קובעת כמה שלבים יש וכל מה שהאפליקציה מציעה: הטופס, ההודעות, דף הלקוח והחשבון. המסך מראה רק את השלב הנוכחי עם פעולה ראשית אחת; מה שהיה מקופל תחת "שלבים קודמים".

```mermaid
flowchart LR
    S{ביקורי אבחון פעילים?} -- כן --> D1[פנייה] --> D2[אבחון] --> D3[הצעה] --> D4[עבודה] --> D5[סיום]
    S -- לא --> P1[פנייה] --> P3[הצעה] --> P4[עבודה] --> P5[סיום]
```

קביעת מועד היא פעולה אחת, והשם וההודעה נגזרים מהשלב: לפני ההצעה "קביעת ביקור אבחון", אחריה "קביעת מועד לעבודה" וההודעה "קבענו ביקור לעבודה".

## מסכים (הדמיה)

> **חשוב:** התמונות הן הדמיה של **המנוע** (הבקאנד והמסד, עם סוכן קולי מדומה), על מסכים **זמניים** ונתונים בדיוניים בלבד. הפרונטאנד האמיתי עוד לא נבנה (שלב 5). ההדמיה עצמה נמצאת מחוץ לריפו.

| | |
|---|---|
| ![יוסי מדבר והסוכן מציע](docs/images/1-yossi-agent.png)<br/>**א.** יוסי מדבר. "הסוכן הבין, עוד לא אושר": הצעה שהוא מאשר או מתקן. | ![דנה מאשרת הערכה](docs/images/2-dana-estimate.png)<br/>**ב.** דנה מאשרת הערכה של 354 ש"ח, כולל חריגה קטנה, פעם אחת. |
| ![עדכון חריגה לדנה](docs/images/3-dana-overrun-update.png)<br/>**ג.** חריגה קטנה של 59 ש"ח: עדכון בלבד, אין צורך לאשר והעבודה לא נעצרת. | ![החשבון המפורט](docs/images/4-final-bill.png)<br/>**ד.** חשבון מפורט: 354, 59 ו-177 מגיעים ל-590. הביקור (118) בנפרד. |
| ![הבית של יוסי](docs/images/5-yossi-home.png)<br/>**ה.** הבית של יוסי: מיקרופון ו"היום שלך". | ![כרטיס לקוח](docs/images/6-customer-card.png)<br/>**ו.** כרטיס לקוח אחרי חיפוש. |

## ארכיטקטורה

```mermaid
flowchart TB
    PRO["בעל מקצוע<br/>דפדפן"] -->|"JWT של המשתמש"| API
    CUS["לקוח<br/>portal.html#token"] -->|"X-Portal-Token"| API
    API["Backend: FastAPI"] -->|"JWT של המשתמש"| DB[("Supabase Postgres<br/>RLS בכל הטבלאות")]
    API -->|"secret key, רק אחרי אימות בעלות או טוקן"| DB
    API --> ST[("אחסון פרטי<br/>קבצים")]
    API --> AI["מנוע AI<br/>OpenAI, עם כללי קוד כגיבוי"]
    API --> EL["OpenAI: תמלול דיבור"]
    API --> MSG["SMS ואימייל<br/>TextMe ו-Resend, מדומים"]
    API --> GC["Google Calendar<br/>יומן שהאפליקציה יצרה"]
    W["משימות מתוזמנות<br/>run_reminders, run_calendar"] --> DB
    W --> MSG
    W --> GC
```

**עקרונות**

1. **מסד הנתונים הוא הסמכות.** כללים מחייבים (תקרה מצטברת, סכומים, מעברי סטטוס) נאכפים בטריגרים ולא בקוד האפליקציה.
2. **AI מציע בלבד.** הקוד שקורא ל-AI כותב רק ל-`ai_tasks`; פעולה מחייבת דורשת אישור נפרד של בעל המקצוע.
3. **אישור קשור לגרסה המדויקת** שהלקוח ראה. גרסה ישנה נדחית.
4. **היסטוריה append-only.** אין עריכה או מחיקה; תיקון הוא אירוע חדש.
5. **סודות רק בצד השרת.** תוכן מלקוחות וקבצים הוא נתונים, לא הוראות ל-AI.

## איך משתמשים ב-Supabase וב-Railway

```mermaid
flowchart LR
    GD["GitHub: dev"] -->|"אינטגרציה: migrations בדחיפה"| SD["Supabase<br/>ma-sikamnoo-dev"]
    GM["GitHub: main"] -->|"אינטגרציה: migrations בדחיפה"| SM["Supabase<br/>ma-sikamnoo-main"]
    GD -.->|"מתוכנן"| RD["Railway: dev<br/>backend, frontend, cron"]
    GM -.->|"מתוכנן"| RP["Railway: production<br/>backend, frontend, cron"]
    RD -.-> SD
    RP -.-> SM
```

בכל פרויקט Supabase: Auth, Postgres עם RLS ו-bucket פרטי לקבצים. שני הפרויקטים במסלול החינמי (פרנקפורט). קו מלא קיים ומוכח, קו מקווקו **מתוכנן**. ב-Railway בכל סביבה שני שירותים (backend ב-FastAPI ו-frontend סטטי) ושתי משימות מתוזמנות (`run_reminders`, `run_calendar`).

| | מצב היום |
|---|---|
| **Supabase** | שני הפרויקטים קיימים. מיזוג לענף מחיל migrations אוטומטית (הוכח). |
| **Railway** | **עוד לא הוקם.** זה שלב 7 ודורש אישור מפורש. בכוונה אין בריפו קובצי תצורה של Railway. |

| שירות | תפקיד |
|---|---|
| Supabase | התחברות, נתונים, קבצים וכללי אבטחה (RLS) |
| Railway | הרצת קוד השרת והמסכים, משימות מתוזמנות, משתני סביבה וסודות |

**איפה כל סוד חי (שמות בלבד, בלי ערכים).** `SUPABASE_SECRET_KEY`, `OPENAI_API_KEY`, `GOOGLE_CLIENT_SECRET`, `TOKEN_ENCRYPTION_KEY` ומפתחות TextMe ו-Resend: **רק בבקאנד**, לעולם לא בדפדפן. `SUPABASE_URL` ו-`SUPABASE_PUBLISHABLE_KEY` אינם סודיים ונמצאים בשני השירותים. ערכים נפרדים לכל סביבה. פירוט ב-[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## נגישות

המוצר חייב לעמוד בחוק הנגישות הישראלי (ת"י 5568). היעד: **WCAG 2.1 רמה AA**, בצד בעל המקצוע, בפורטל, ובהודעות ובמסמכים. הקול הוא הפעולה הראשית, ותמיד יש חלופה מלאה בהקלדה. אין סרגל נגישות; מתקנים את הקוד.

- [docs/ACCESSIBILITY.md](docs/ACCESSIBILITY.md): בסיס חוקי, רשימת בדיקה לכל מסך, תהליך בדיקה ושער שחרור.
- `tools/a11y`: בדיקת axe ברוחב 1280, 200% ו-320. `cd tools/a11y && npm ci && npm run a11y -- <קובץ-או-כתובת>`.
- `.githooks/a11y-lint.mjs`: עוצר commit של קובץ `.html` עם הפרה בסיסית.
- [frontend/pages/accessibility.html](frontend/pages/accessibility.html): טיוטת הצהרת הנגישות (פרטי הקשר ימולאו לפני עלייה לאוויר).

היעד אינו הצהרה על עמידה בתקן: נדרשת בדיקה של מורשה נגישות לפני עלייה לאוויר.

## אבטחה

- **RLS בכל הטבלאות.** בקשות של בעל מקצוע רצות עם ה-JWT שלו, ולכן באג בבקאנד לא חושף נתונים של אחר.
- **אין DELETE מהלקוח.** היסטוריה לא נמחקת ולא מתעדכנת אחורה.
- **אישורים קשורים לגרסה.** הטריגר דוחה אישור של גרסה שלא הוצגה.
- **טוקני פורטל:** 32 בתים אקראיים, נשמר רק SHA-256, נשלח ב-fragment ולא בלוגים, עם תוקף, ביטול ו-rate limit.
- **סקירת אבטחה עצמאית בכל סבב.** הממצאים ומצבם ב-[wiki/security.md](wiki/security.md).
- הריפו ציבורי: אין בו מפתחות, ונתוני ההדגמה בדיוניים.

## מבנה הריפו

| תיקייה | תוכן |
|---|---|
| [backend](backend/SPEC.md) | FastAPI, בדיקות, משימות מתוזמנות |
| [supabase](supabase) | migrations, seed בדיוני, בדיקות מסד נתונים |
| [frontend](frontend/SPEC.md) | אפיון ושלד (המסכים בשלב 5) |
| [docs](docs/PRD.md) | [PRD](docs/PRD.md), [UX](docs/UX.md), [שלבים](docs/PHASES.md), [ארכיטקטורה](docs/ARCHITECTURE.md), [API](docs/API_SPEC.md), [סכימה](docs/DATABASE_SCHEMA.md), [פריסה](docs/DEPLOYMENT.md) |
| [tools/a11y](docs/ACCESSIBILITY.md) | בדיקת נגישות אוטומטית (axe) |
| `demo` | הדמו החי ל-GitHub Pages: בנייה (`build.mjs`), דמיית API בדפדפן (`mock.js`), דף פתיחה ובדיקה (`test.mjs`) |
| [wiki](wiki/index.md) | זיכרון הפרויקט: יומן, החלטות, אבטחה, נגישות |
| `.githooks`, `.claude` | hooks לעדכון wiki ו-README, וחסימת קריאת קובצי סודות |

## הרצה ובדיקות

</div>

```bash
# מסד נתונים (Node בלבד, בלי Docker)
cd supabase/tests && npm ci && npm test

# בקאנד (בלי רשת)
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt   # Linux/Mac: .venv/bin/pip
.venv/Scripts/python -m pytest

# הרצה מקומית: קובץ סביבה מקומי לפי backend/.env.example (לא נכנס ל-git)
.venv/Scripts/python -m uvicorn app.main:create_app --factory --env-file <local-env-file> --port 8000

# בדיקות ה-hooks, ו-hooks בכל clone חדש (פעם אחת)
node --test .claude/hooks/*.test.mjs .githooks/*.test.mjs

# אפליקציה מקומית (API + דפים באותו מקור, 127.0.0.1:8080, DEV בלבד): .venv/Scripts/python run_local.py <local-settings-file>
# E2E בדפדפן ובדיקת נגישות לכל דף ומצב, בלי רשת (דורש tools/a11y מותקן, PYTHON = python של ה-venv):
cd frontend/tests && npm test

# דמו חי (אחרי npm ci ב-tools/a11y): בנייה ל-_site ובדיקה, כולל תמונות ה-README
cd demo && npm run demo:build && npm run demo:test

# נגישות: בדיקות הכלי, ובדיקת דף
cd tools/a11y && npm ci && npm test && npm run a11y -- ../../docs/status.html
git config core.hooksPath .githooks
```

<div dir="rtl">

פרטי הגדרות ב-[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). הבדיקה החיה מול Supabase DEV (`backend/run_live_tests.py`) אופציונלית ונדלגת כברירת מחדל. ההדמיה שבתמונות היא כלי מקומי מחוץ לריפו, שמשתמש בבקאנד של הריפו.

## מצב הפרויקט

_החלקים הבאים נוצרים אוטומטית על ידי `.githooks/update-readme.mjs` בכל commit. אין לערוך אותם ידנית._

### התקדמות לפי שלבים

<!-- AUTO:progress -->
**סה"כ: 70 מתוך 82 משימות (85%)** `▓▓▓▓▓▓▓▓▓▓░░`

| שלב | משימות | התקדמות |
|---|---|---|
| P1 – מוצר ו-UX | 8/8 | `▓▓▓▓▓▓▓▓▓▓▓▓` 100% |
| P2 – Git ומבנה | 2/2 | `▓▓▓▓▓▓▓▓▓▓▓▓` 100% |
| P3 – Supabase | 6/6 | `▓▓▓▓▓▓▓▓▓▓▓▓` 100% |
| P4 – בקאנד | 10/10 | `▓▓▓▓▓▓▓▓▓▓▓▓` 100% |
| P4b – עדכון 30.11.2026 | 25/28 | `▓▓▓▓▓▓▓▓▓▓▓░` 89% |
| P5 – פרונטאנד | 14/16 | `▓▓▓▓▓▓▓▓▓▓▓░` 88% |
| P6 – AI ואינטגרציה | 4/7 | `▓▓▓▓▓▓▓░░░░░` 57% |
| P7 – Railway וקבלה | 1/5 | `▓▓░░░░░░░░░░` 20% |

```mermaid
pie showData
    title משימות בכל השלבים
    "בוצעו" : 70
    "פתוחות" : 12
```
<!-- /AUTO:progress -->

### במספרים

<!-- AUTO:numbers -->
| מדד | כמות |
|---|---|
| קבצי migration | 19 |
| טבלאות במסד | 25 |
| נקודות קצה ב-API | 80 |
| בדיקות בקאנד (pytest, בלי הבדיקות החיות) | 566 |
| בדיקות מסד נתונים | 102 |
<!-- /AUTO:numbers -->

### עדכונים אחרונים

<!-- AUTO:recent -->
- `2026-12-14` תיקוני אבטחה ל-workflow של הדמו, והפריסה הראשונה
- `2026-12-14` הדמו מוזג ל-dev ופורסם ב-GitHub Pages
- `2026-12-14` דמו לתיק עבודות
- `2026-12-13` מיגרציות 13.12 הוחלו על DEV, פריסה ל-Railway dev ושירותי cron
- `2026-12-13` מדריך: אישור התנאים לכל מי שנכנס, ומצב הסגירה של סבבי Grok
- `2026-12-13` סקירת אבטחה עצמאית לסבבי Grok 1+2, ואימות
<!-- /AUTO:recent -->

עודכן לאחרונה: <!-- AUTO:updated -->
2026-12-14
<!-- /AUTO:updated -->

## ענפים

`dev` לפיתוח, כל פיצ'ר ב-`feature/<שם>`. `main` לפרודקשן, רק דרך Pull Request.

</div>
