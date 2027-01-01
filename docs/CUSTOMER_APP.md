# אפליקציה לשני הצדדים: בעל מקצוע ולקוח

החלטות בעל המוצר, 1.1.2027:
- בפתיחה הראשונה שואלים: "אני בעל מקצוע" או "אני לקוח".
- הלקוח מקבל באפליקציה את אותם מסכים ואותן פעולות שיש לו היום דרך הקישור בוואטסאפ, **ולא שום פעולה נוספת**. בלי סוכן, בלי הקלטות, בלי פנייה חדשה, בלי שאלות.
- כניסה עכשיו עם הקישור מהוואטסאפ. כניסה עם טלפון וקוד ב-SMS: בהמשך, אחרי הפעלת TextMe. לא בונים לה הכנות.
- התראה לטלפון רק אם הלקוח הדליק. הוואטסאפ נשאר כרגיל.
- **עתיד, לא בונים:** הלקוח שולח תמונה של התקלה, משויכת ללקוח ולעבודה, ובעל המקצוע מחליט על הצעה ראשונית, אבחון ראשוני או ביקור.
- סביבת הפיתוח בלבד.

## 1. Choosing a side
- New page `start.html` and the manifest `start_url`. Nothing chosen: one question, two big buttons, one line of explanation each. Remembered on the device (localStorage, the role only). Chosen: goes straight to the professional's home/login or to the customer's screen, without a flash of the question.
- A signed-in professional and every existing direct address (home, login, portal link) never see the question. Opening a WhatsApp link never asks and never changes a stored choice of "professional".
- Change of side: a plain link on the login page ("אני לקוח") and on the customer's screen ("אני בעל מקצוע"). A tradesperson can also be someone's customer: both can live on one device, without signing the professional out.
- Professionals are still by invitation only.
- The professional's first-use explanation stays. The customer gets no tour: at most three short lines on the empty screen.

## 2. The customer's access (security, read twice)
- Reuse `portal_tokens` and every `/portal` route as they are. New: `portal_tokens.kind` ('link' default, 'app').
- `POST /portal/app` with a live LINK token creates an 'app' token for the same job and returns it once. An app token can never create another token. Same rate limits, same uniform 404, hash only in the database, audit entry. No backend answer lists jobs by phone, name or e-mail: a device sees only what it holds a token for.
- App tokens have their own cap per job (5, the oldest ends), separate from the links' cap. They live 30 days from last use while the job is open (extended on use, at most once a day), and after the job is finished end exactly like links (`AFTER_DONE_DAYS`).
- Everything that ends links ends app tokens too: revoke by the professional, change of the customer's phone, anonymising, deletion. Tests for each.
- Grants/RLS as today (only service_role reads the table); extend the database tests.
- On the device: tokens in localStorage of our own origin only, never in an address that is requested, a log, the service worker cache or the demo's storage. Customer API answers are `no-store`. "הסרה מהטלפון" (per job) deletes the local token and revokes it on the server.
- CSP stays as strict as it is.

## 3. The customer's screens
- `my.html`, "העבודות שלי": one card per job: business name, the job, one status line from the server (waiting for your answer / visit on … / at work / finished), ordered: waiting first. With one job open it directly. A dead token is removed quietly with one line ("העבודה הזו כבר לא זמינה, בקשו קישור חדש").
- Press → the SAME customer page as the link (one module, no second copy): same content, same single approve/decline, same call button, same calendar file, same everything, plus a way back. No agent button, no microphone, no recording anywhere.
- Adding a job: (a) on the customer page opened from WhatsApp, one quiet line "לשמור באפליקציה" when the app or browser shares storage; (b) inside the app, a box "הדביקו את הקישור מהוואטסאפ" that accepts the whole message too and finds OUR link in it; other addresses are refused. iPhone: a link from WhatsApp opens in Safari, whose storage the installed app does not share. So there the page shows "העתקת הקישור" with one line on how to paste it in the app. Say honestly what works where.
- Installing: short, platform-specific line (Android install prompt when offered; iPhone: share, add to home screen), only on the customer's own screen, dismissible for good.
- Mobile first, the existing visual language (UX.md, base.css), 320px, keyboard, focus, screen reader, axe 0. Hebrew in the owner's plain tone.

## 4. Notifications to the customer (opt-in)
- New table for customer push subscriptions, tied to the app token (on delete cascade), service_role only. Reuse push.py sending and the existing service worker. The permission question appears only after a press on "להדליק התראות", never by itself.
- Sent when something starts waiting for the customer (visit, estimate, addition, permission, a corrected request, a moved or cancelled visit). One per job at a time (tag). Lock screen text holds the business name and "מחכה לך תשובה" / "יש עדכון" only: no amount, address or job details. Opens that job, or the list when the app was closed. Token ended: nothing is sent. A failure to send never fails the professional's action.
- Not at all on a device that did not allow; iPhone needs the installed app: say so in one line.

## 5. Around it
- Professional's side: no new screens. The WhatsApp message does not change. In "איך זה עובד" and in guide.html one short item: the customer can also keep the job in the app.
- The privacy page: what is kept on the customer's phone, how to remove it, notifications.
- Demo: the choice of side and the customer's screens work in the demo; promo video script gets one scene if the scenes are built from real screens.
- README, wiki (log, index, a decision page with the photo idea as future only), status.html.
- Agent: no agent for the customer. Hand back a list of facts the professional's agent should know; do not edit agent files.

## 6. Tests
Unit, database, e2e as customer: first open → customer → paste message → one card → approve → the professional sees it; two jobs of two professionals on one device never mix; professional signed in and customer on one device; revoked/expired/finished token; stale view (409) inside the app; offline; paste of junk, of another site's link, of a link with text around it; role change; push allowed, refused, ended token; the link flow without the app is unchanged. axe on every new screen.
