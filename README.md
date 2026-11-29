# מה סיכמנו

תיעוד עבודה וניהול הסכמות לבעלי מקצוע עצמאיים: מה סוכם, מה השתנה, מה אושר ומה בוצע.

**מצב:** אפיון, סכימת מסד נתונים נבדקת ושלד. אין עדיין קוד אפליקציה. ההתקדמות ב-[docs/PHASES.md](docs/PHASES.md).

| תיקייה | תוכן |
|---|---|
| [frontend](frontend/SPEC.md) | אפיון ושלד פרונטאנד |
| [backend](backend/SPEC.md) | אפיון ושלד בקאנד |
| supabase | migrations, seed ובדיקות |
| docs | [PRD](docs/PRD.md) · [ארכיטקטורה](docs/ARCHITECTURE.md) · [סכימה](docs/DATABASE_SCHEMA.md) · [API](docs/API_SPEC.md) · [פריסה](docs/DEPLOYMENT.md) · [UX](docs/UX.md) |

## בדיקות מסד הנתונים

```bash
cd supabase/tests
npm ci
npm test
```

נדרש Node. אין צורך ב-Docker.

## ענפים

`dev` לפיתוח. `main` לפרודקשן, רק דרך Pull Request. סודות במשתני סביבה בלבד, לפי `backend/.env.example`.
