# אפיון פרונטאנד (P5)

HTML, CSS ו-JavaScript בלי framework. עיצוב: [UX](../docs/UX.md), חוזה: [API_SPEC](../docs/API_SPEC.md).

| תיקייה | אחריות |
|---|---|
| `pages` | דף HTML למסך |
| `css` | טוקנים ורכיבים משותפים |
| `js` | `api.js`, `auth.js`, ומודול לכל דף |
| `assets` | אייקונים |

| דף | מסכי האפיון |
|---|---|
| `login.html` | 1 |
| `dashboard.html` | 2 |
| `work-orders.html` | 3 |
| `work-order-new.html` | 4 |
| `work-order.html` (לשוניות) | 5, 6, 8, 9, 10 |
| `document.html` | 7 |
| `portal.html` | 11, 12 |
| `complete.html` | 13 |

## כללים

1. `dir="rtl" lang="he"`, מובייל תחילה, נוחות בדסקטופ.
2. טקסט דינמי רק עם `textContent`. בלי `innerHTML` על נתונים.
3. הפרונטאנד מכיר publishable key בלבד.
4. `portal.html` קורא טוקן מ-`location.hash`, מסיר אותו מהכתובת, שומר ב-`sessionStorage`, ולא טוען סקריפטים חיצוניים. `Referrer-Policy: no-referrer`.
5. בקשת אישור שולחת את הגרסה **שהוצגה**. על 409: טעינה מחדש והודעה "הבקשה עודכנה".
6. לפני שליחה מחייבת: מסך אישור. הצעת AI לעולם לא נראית כעובדה.
7. מצבי טעינה, ריק, שגיאה ואין רשת בכל מסך. טיוטת טקסט נשמרת מקומית.
8. הקלטה ב-MediaRecorder, עם העלאת קובץ כחלופה.
