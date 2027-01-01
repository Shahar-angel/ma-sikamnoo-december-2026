# Google Calendar: הגדרה ואימות (לבעל המוצר)

`APP_DOMAIN` בכל מקום הוא כתובת האפליקציה שלכם (למשל `app.example.com`). לא מכניסים לריפו כתובות אימייל, מזהים או סודות.

מקורות (נבדקו 30.12.2026): [OAuth לאפליקציות שרת](https://developers.google.com/identity/protocols/oauth2/web-server), [תפוגת אסימונים](https://developers.google.com/identity/protocols/oauth2), [אימות הרשאות רגישות](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification), [מדיניות נתוני משתמש](https://developers.google.com/terms/api-services-user-data-policy), [הרשאות Calendar](https://developers.google.com/workspace/calendar/api/auth).

## ההרשאה

רק `https://www.googleapis.com/auth/calendar.app.created` (יומן משנה שהאפליקציה יוצרת). התיעוד הפומבי לא אומר אם היא רגישה. **בודקים במסך Data Access** באיזו קבוצה היא מופיעה: אם Non-sensitive, מספיק אימות מותג (שלב ו), בלי וידאו ובלי נימוק. אם Sensitive, ממשיכים גם לשלב ז.

## השלבים ב-Google Cloud (console.cloud.google.com)

א. ליצור פרויקט, ואז APIs & Services > Library > **Google Calendar API** > Enable.
ב. Google Auth Platform > **Branding**: שם האפליקציה, אימייל תמיכה, לוגו, Application home page `https://APP_DOMAIN/pages/about.html`, Privacy policy `https://APP_DOMAIN/pages/privacy.html`, Terms of service: להשאיר ריק (שדה לא חובה; אין עדיין דף תנאים פומבי), Authorized domain (הדומיין), אימייל ליצירת קשר.
ג. **Audience**: External. במצב Testing מוסיפים Test users (עד שמפרסמים). **במצב Testing החיבור פג אחרי 7 ימים** והאפליקציה מבקשת חיבור מחדש.
ד. **Data Access** > Add or remove scopes > להוסיף רק את ההרשאה שלמעלה.
ה. **Clients** > Create client > Web application. Authorized redirect URI, בדיוק: `https://APP_DOMAIN/pages/calendar-return.html` (אפשר להוסיף `http://localhost:8000/pages/calendar-return.html` לניסוי מקומי). להעתיק Client ID ו-Client secret.
ו. **Search Console**: לאמת בעלות על הדומיין עם אותו חשבון Google. ואז Audience > **Publish app**.
ז. רק אם ההרשאה רגישה: **Verification Center** > להגיש, עם הנימוק והוידאו שלמטה.

## משתנים בשרת (גם במשימה המתוזמנת)

`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (סודי), `GOOGLE_REDIRECT_URI` (זהה תו לתו לשלב ה), `TOKEN_ENCRYPTION_KEY` (סודי, מפתח Fernet). כולם יחד או אף אחד. המשימה: `python run_calendar.py` כל 5 דקות.

## לפני ההגשה

- דף הבית הפומבי הוא `/pages/about.html` (בלי התחברות, עם פסקה באנגלית לבודק). `/` ממשיך להפנות לאפליקציה, לכן בטופס מזינים את הכתובת המלאה של הדף.
- מדיניות הפרטיות עדיין טיוטה (שם המפעיל ואימייל לפרטיות מוגדרים בפריסה) וכדאי שעורך דין יעבור עליה.
- אין דף תנאי שימוש פומבי (`terms.html` הוא מסך אישור למחוברים).

## Consent screen texts (English)

- **App name:** Ma Sikamnoo
- **Short description:** Ma Sikamnoo helps tradespeople record what was agreed with their customers. When a professional connects Google Calendar, the app keeps their customer appointments in a separate calendar it creates.

## Scope justification (English, for the form)

> Scope: https://www.googleapis.com/auth/calendar.app.created
> Ma Sikamnoo is used by tradespeople to schedule visits with their customers. With the user's consent the app creates one secondary calendar named "מה סיכמנו" and creates, updates and deletes only the events it writes there, so that a confirmed, rescheduled or cancelled appointment is reflected on the professional's phone with reminders. The app never reads the user's primary calendar or any other calendar or event. This is the narrowest scope that allows writing events: calendar.events and calendar would grant access to all the user's calendars, which the app does not need.

## Demo video script (English, unlisted YouTube video, about 2 minutes)

1. Show the public home page at https://APP_DOMAIN/pages/about.html and open the privacy policy, scrolled to the Google Calendar section.
2. Sign in as a test professional. Open "My appointments" and press "Connect Google Calendar".
3. On Google's consent screen: switch the language to English, show the app name, show the address bar with the client_id, show the requested permission, press Allow.
4. Back in the app: the message that the calendar is connected.
5. Create an appointment for a fictitious customer. Open Google Calendar: the new calendar "מה סיכמנו" with the event (wait for the next scheduled sync).
6. Reschedule the appointment in the app, show the event move. Cancel it, show the event disappear.
7. Back in the app press "Disconnect" and show the connection removed from the Google Account permissions page.

Say or caption each step in English. Use only fictitious names and phone numbers.

## הוראות בעברית לצילום

1. להכין משתמש ניסיון ולקוח בדוי. לא להראות פרטים אמיתיים.
2. להקליט את המסך כולו, כולל שורת הכתובת (Windows: מקש Windows+Alt+R, או OBS).
3. לבצע את שבעת השלבים לפי הסדר. אחרי יצירה ושינוי של פגישה ממתינים עד 5 דקות לסנכרון.
4. להעלות ל-YouTube כ-**Unlisted** ולהדביק את הקישור בטופס.
