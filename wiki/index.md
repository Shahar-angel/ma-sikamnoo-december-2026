# Wiki – מה סיכמנו דצמבר 2026

נקרא ראשון. כללי הניהול ב-`CLAUDE.md` סעיף 5.

## מצב ב-30.11.2026

אפיון מאושר. Supabase DEV פעיל. בקאנד (שלב 4) נבדק מקומית ומול DEV. אין עדיין מסכים. סגנון "דף עבודה" נבחר. התסריט אושר. דרישות מ-30.11.2026: כסף, פגישות, תזכורות, Google Calendar, לקוחות, חשבון וסוכן קולי בהדמיה מומשו (סבבים 1 עד 5). ממצאי האבטחה בסכימה תוקנו ([[security]]). תוכנית P4b אושרה. הבדיקה החיה עברה. סבב 1 (כסף) הושלם ונבדק חי על DEV. סבב 2 (פגישות) הושלם ונבדק חי על DEV. סבבים 1 עד 3 נבדקו חי; 4 (Google Calendar) ו-4ב (לקוחות וחשבון) ב-dev, נבדקו חי (5 passed). סבב 5 (קול, הדמיה) ב-dev, נבדק חי (6 passed). תוכנית המסכים (P5) אושרה; נגישות הושלמה; סבב 4ג ב-dev ונבדק חי (7 passed); בביצוע: סבב מסכים 1. שני פרויקטי Supabase מחוברים ל-GitHub.

## דפים

- [[decisions]] – החלטות בעל המוצר והנחות פתוחות
- [[database]] – מה המסד אוכף ומה לא נבדק
- [[security]] – ממצאי אבטחה ומצבם
- [[accessibility]] – נגישות (ת"י 5568, WCAG 2.1 AA): יעד, כלים ופתוח
- [[log]] – יומן כל הפעולות
- [[changes]] – רשימת קבצים אוטומטית לכל commit

## מקורות

- `docs/ACCESSIBILITY.md` – נגישות: חוק, רשימת בדיקה, תהליך
- `docs/PRD.md`, `docs/PHASES.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_SCHEMA.md`, `docs/API_SPEC.md`, `docs/DEPLOYMENT.md`, `docs/UX.md`, `docs/P4B_PLAN.md`
- `backend/SPEC.md`, `frontend/SPEC.md`
- `docs/status.html` – דף מצב לבעל המוצר
- `README.md` – חלקים מתעדכנים אוטומטית (התקדמות, מספרים, פעולות אחרונות) דרך `.githooks/update-readme.mjs`
