# דמו חי לתיק עבודות

כתובת: https://shahar-angel.github.io/ma-sikamnoo-december-2026/ (GitHub Pages, נפרס מ-`dev` ו-`main` על ידי `.github/workflows/demo.yml`, רק אם `demo/test.mjs` עבר).

## איך זה בנוי
- `demo/build.mjs <outdir> --base=/<repo>`: מעתיק `frontend/{pages,js,css,assets}` כמו שהם, מוסיף `config.js` של הדמו (כתובות API ו-Auth פיקטיביות), `demo/mock.js` (נטען לפני סקריפטי האפליקציה), סרגל "דמו" נגיש בכל דף ואת `demo/index.html`.
- `mock.js` מחליף את `fetch` לכתובות הדמו בדמיה: צורות הנתונים נגזרו מ-`backend/app/schemas` ומהתשובות האמיתיות של שרת ה-E2E. כל תשובת AI קבועה. נתונים: 8 לקוחות בדויים (050-000-xxxx), ביקורים להיום, הצעה אחת שממתינה ועבודה גמורה עם חשבון.
- קוד האפליקציה לא משתנה. היחיד שמשתנה בפלט: קידומת תת-הנתיב על נתיבים מוחלטים, כי Pages מגיש תת-נתיב והאפליקציה משתמשת ב-`/pages/...`.
- הקלדה במקום הקלטה ("בדמו – הקלידו"), הודעת וואטסאפ מוצגת בחלון ולא נשלחת, ופעולות מחוץ למסלול מחזירות "בדמו לא זמין" (503 מדומה, הודעה בתוך המסך).

## בדיקות
`demo/test.mjs`: זרימה של 7 צעדים, אפס שגיאות קונסול ובקשות שנכשלו, axe ב-1280 וב-320, תמונות ל-`docs/images/demo-*.png`. ה-hook `pre-commit` מריץ אותה כשקבצי `frontend/` או `demo/` נכנסים ל-commit.

## סרטון הצגה
`video/` (HyperFrames, עברית, 9:16, 55 שניות). המסכים נלקחים מ-`docs/images/demo-*.png` שהבדיקה יוצרת (`video/prepare.mjs`), ולכן שינוי במסכים משנה את הסרטון. ב-CI: job `video` ב-`demo.yml` מרנדר, ו-`deploy` מפרסם ב-`/video/ma-sikamnoo-promo.mp4` (כשל ברינדור לא חוסם את האתר). ב-pre-commit רק `hyperframes check`. מוזיקה: Carefree, Kevin MacLeod, CC BY 4.0. ראו [[log]].

## פתוח
Pages במצב "GitHub Actions" ואישור `dev` בסביבת github-pages (הגדרות GitHub, ידני). ראו [[log]] ו-`docs/DEPLOYMENT.md`.
