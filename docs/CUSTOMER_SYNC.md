# סנכרון מלא בין בעל המקצוע ללקוח

החלטות בעל המוצר, 1.1.2027:
- הלקוח מזוהה לפי מספר הטלפון שבעל המקצוע הזין. מספר לבדו אינו הוכחה, ולכן עכשיו ההצטרפות היא דרך **קישור הזמנה** שנשלח אליו בוואטסאפ. כניסה עם טלפון וקוד ב-SMS, שתראה את כל בעלי המקצוע יחד: **בהמשך**, אחרי הפעלת TextMe. לא בונים לה הכנות.
- ההזמנה היא שורה נפרדת ואופציונלית, **רק בהודעה הראשונה** לכל לקוח. בתיק הלקוח יש כפתור לשליחה חוזרת.
- אחרי ההצטרפות, כל עבודה שנשלחה ללקוח, גם חדשה, מופיעה אצלו לבד. מי שלא הצטרף מאשר בקישור הרגיל כמו היום.
- מסכים פתוחים מתעדכנים לבד בשני הצדדים.
- הלקוח לא מקבל שום פעולה חדשה.

## 1. Access (security, read twice)
- Extend `portal_tokens`: `customer_id` (nullable) and kinds `invite`, `member`. CHECK: link/app have work_order_id and no customer_id; invite/member have customer_id and no work_order_id. Composite FK to customers(id, owner_id) if the schema has that pattern. New migration, later than 20270102090000.
- `portal.resolve()` accepts only link/app. A separate resolver accepts only the kind its route needs. Every wrong kind is the SAME 404. Test every existing /portal route with an invite and a member token, and the new routes with link/app tokens.
- `POST /portal/join` (invite token) -> creates a `member` token, returned once, plus the business name. An unused invite works until it expires (portal_token_days); the first successful join shortens it to 24 hours from then (never lengthens it): an iPhone needs it twice (Safari, then the installed app), and a message forwarded later opens nothing. At most 5 live members per customer; a further join gets the same 404 and no joined phone is pushed out. A member token never creates an invite or a member.
- `GET /portal/join` (invite token) -> the business name only, for the page before the press. Nothing is joined without a press.
- `POST /portal/sync` (member token, body: the work order ids this phone holds a live token for, max 100) -> new per-job `app` tokens for the jobs that are missing, and the ids of held jobs that are no longer available. Everything else on the customer's side keeps working with those per-job tokens exactly as today.
- Which jobs: same owner, and customers of that owner whose normalised phone (reuse the project's normaliser if there is one; 05x and +9725x are equal) equals the invited customer's phone. A filler number (the last 7 digits all the same) and the professional's own number never join two customer cards; one card with such a number works in full. NEVER another owner. Only jobs the professional sent: at least one `link` token exists for the job, and the professional has not stopped its links since (revocation by the cap is not a stop: tell them apart reliably, e.g. a stop also ends app tokens; prove it with tests). Never drafts. A finished job follows the existing AFTER_DONE_DAYS rule, including for tokens made by sync.
- The app-token cap per job (5) must not make phones fight: a phone asks only for what it lacks, and a cap that ends a token must not cause an endless re-issue loop between 6 phones (members are capped at 5 too; think it through and test).
- Members live 90 days from last use, extended at most once a day.
- Everything that ends access ends these too: phone change (extend the trigger), anonymise, delete, and the new "ניתוק מהאפליקציה" of the professional. Disconnecting ends invites, members, and the app tokens of that customer's jobs, not the plain links.
- Same rate limits, audit entries, hash only in the database, `no-store`, no token in an address that is requested, no logs. RLS/grants as today; extend the database tests.
- A job link still opens ONE job. Saving a job from it does not connect the whole customer: people forward quotes to others.

## 2. The WhatsApp message
- `POST /work-orders/{id}/portal-link` also returns `invite_url` when this is the customer's first message: no invite was ever made for them, or the last one is under 10 minutes old and unused (the professional pressed send again). Concurrency safe enough that two presses never fail the sending. If making the invite fails, the message goes without it.
- messages.js: after the approval link, a blank line, then: `רוצים לראות הכול במקום אחד? אפשר להצטרף לאפליקציה (לא חובה):` and the link. The approval link stays first and the message otherwise unchanged. All message kinds use one shared place.
- Professional's customer page: one quiet block "האפליקציה של הלקוח": "עוד לא הצטרף/ה" + "שליחת הזמנה בוואטסאפ", or "מחובר/ת מאז <date> · N טלפונים" + "ניתוק מהאפליקציה" (asked first; with more than one phone also the latest join date and that it closes them all). While an invitation is live and nobody joined: "ביטול ההזמנה". Neutral wording. Hide the send button when the customer has no usable phone.
- Agent (rule 5 in CLAUDE.md): both actions in the catalogue, the sending and the disconnect need a press. Facts for its guide answers. No other agent changes.

## 3. The customer's side
- New `join.html#<token>`: "להצטרף לאפליקציה של <business>?", one line of what they get, one button "הצטרפות". Press -> stored -> my.html with all the jobs. iPhone in Safari: joining works right there in the browser; below it one short explanation of adding to the home screen and pasting the same link there.
- device.js keeps members beside jobs. my.html syncs every member on load, on return to the screen and on the timer; covers notifications for new jobs. The paste box accepts an invite link as well as a job link (link.js, strict origins and path).
- Notifications: a member may hold the push subscription, so a NEW job notifies a joined customer whose app is closed. One notification per event even when the phone has both a job and a member subscription (same endpoint): dedupe by endpoint. A member notification opens my.html?list=1. Text rules unchanged.
- "ניתוק" on the customer's side: a small "יציאה מהאפליקציה של <business>" on my.html removes the member and its jobs from the phone and revokes them. Without it a removed job would come back at the next sync: removing a single job of a member must stay removed on that phone.
- Privacy page, accessibility, demo (fake API), 320px as usual.

## 4. Screens that update by themselves, both sides
- One small shared module. When the screen is visible: about every 30 seconds, and at once on return to it (visibilitychange/pageshow). Nothing when hidden or offline; back off on errors, silently. Check it against the rate limits (many customers behind one IP, several tabs).
- Used by: portal.html, my.html (customer); job.html, customer.html, customers.html, appointments.html (professional). home.html already polls: reuse the module there only if it makes the code smaller.
- Redraw ONLY when the data really changed. Never while the person is typing, has unsaved input, has a dialog/sheet open, a request is running, or the agent's card is being answered: wait for the next quiet moment. Keep scroll, open details and focus (if the focused element is gone, focus the heading). Announce once, politely: "העמוד התעדכן".
- On the customer's page a change in what waits for approval is replaced with the new content before any press; the hash check on the server stays as it is. An answer is never swapped under the finger: when a silent refresh brings another hash while a request waits, the old content stays, both buttons are off, and "הצגת העדכון" redraws. A request that disappeared is simply redrawn.

## 5. Tests
Unit, database, e2e and axe. E2E, two separate browser contexts, both directions, without any reload by the test:
1. first message has the invite line, the second does not; joining; the existing job is there; the professional's page says connected.
2. professional sends a new job -> appears at the customer alone; estimate, visit, addition, finish -> the open customer page changes alone.
3. customer approves/declines -> the professional's OPEN job page changes alone.
4. two professionals with the same customer phone: nothing of one is reachable with the other's member token.
5. same professional, two customer cards with one phone in two formats: both jobs appear.
6. stop links of one job, disconnect, phone change, anonymise, leaving on the phone, removed single job, expired invite, member cap, iPhone paste.
7. typing in a form while a change arrives: nothing is lost.
8. a customer who never joined: everything as today.

## 6. After the security review (2.1.2027)
- "ביטול הקישורים ללקוח" on a job also ends the customer's live invitations.
- A revoked newest invitation: the next message carries none by itself; only "שליחת הזמנה בוואטסאפ" does.
- `/portal/sync` calls that issue tokens: 10 a minute per member.
- A push goes to a joined phone only for a job that has a live link.
- The same number written another way is not a phone change: nothing ends.
