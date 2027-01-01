# Tester round, part 2 (owner's decisions, 1.1.2027). Where it differs from TESTER_ROUND.md, this file wins.

Owner's decisions: one approve / decline for EVERYTHING together; a declined customer is not asked for a reason; the schedule shows only approved visits; the screen's name is "השבוע שלי"; each customer card has two quick buttons: WhatsApp and the next step.

## 1. One answer for everything (replaces the separate answers in B)
Rule: whatever waits for the customer on this job at this moment (visit, estimate with its overrun, permission, addition) is ONE request with ONE "מאשר/ת" and ONE "לא מאשר/ת". Never two pairs of buttons on the page.
- Message and page show the same one request: first the visit (kind, weekday, date, hour, address, fee), then the estimate with all details, then the rest. The button says what is approved: "מאשר/ת את המועד ואת ההצעה, ₪2,832" / "מאשר/ת את המועד" / "מאשר/ת את ההצעה, ₪..." / "מאשר/ת את התוספת, ₪...".
- Whatever the professional sends (from any button), the message holds everything that is waiting, not only the last thing.
- Server: one portal call answers the whole request, bound to one hash over exact ids + versions of all its parts. ATOMIC in the database: all parts are approved (or declined) or none. Something changed in between: nothing is recorded, the page shows the new state. The evidence per part (binding records, versions, events) stays as today. The old per-part portal routes must not allow a partial answer (remove them if nothing else uses them).
- Idempotent: a double press or a lost connection never records twice or half.
- The visit's time passed before the answer: the request cannot be approved as it is; the page says so simply, and the professional gets "המועד עבר" with the next step to set a new one. The estimate is not lost.
- Declined: all parts are declined. The professional sees "הלקוח לא אישר" (one line, one news item, not one per part), with WhatsApp to the customer and "תיקון ושליחה שוב": one sheet filled with what was sent (time and estimate); change either one or both, one send, one new request. What was not changed is carried over as it was.

## 2. Diagnosis visits: every path must work and be tested, as professional and as customer
a. Diagnosis only, no estimate yet (the common case): approve / decline the visit only. Message and page say in one line that the estimate comes after the diagnosis ("הצעת המחיר תישלח אחרי ביקור האבחון"). Free or paid; a paid one shows its price with VAT, apart from the work's price, and is part of what is approved.
b. Diagnosis + estimate agreed already: one request for both.
c. After the diagnosis: estimate alone, or estimate + work visit in one request.
d. No diagnosis: work visit + estimate, estimate only, or visit only.
e. Estimate rejected after an approved and finished diagnosis: the diagnosis and its fee stay as they were.
f. A visit that was already approved is never asked again when an estimate follows; moving an approved visit asks only about the new time (the existing 30-minute rule stays); the approved estimate stays approved.
g. Cancelling a visit while the estimate waits: the request goes on with the estimate alone (and the other way round); the page and the lists say so.
Everywhere an estimate's state is shown, a job waiting for its diagnosis says "הצעה אחרי האבחון" and never looks like something is missing.

## 3. Customers screen (replaces E's look; its status logic stays)
Not a grocery list: a working board for a phone held in one hand.
- On top: a compact row of status tabs with counts: "מחכה לכם", "מחכה ללקוח", "בעבודה", "הסתיים". Opens on the first one that has something, with "מחכה לכם" first. Search stays within reach (small, one field), finding in all statuses.
- Each customer is a card: big name, job title, ONE line that says what is going on in plain words and since when ("ההצעה נשלחה לפני יומיים, אין תשובה", "ביקור מחר ב-10:00", "לא אישר/ה אתמול"), a status colour plus word, and two thumb-size buttons: the NEXT STEP (one action that fits the state: "קביעת מועד", "שליחת הצעת מחיר", "שליחה שוב", "תיקון ושליחה שוב", "התחלת העבודה", "סיום העבודה", "עבודה חדשה") and "וואטסאפ". The rest of the card opens the job file. Within a status: the most urgent first (oldest waiting, nearest visit).
- No amounts on the cards. No table, no dense rows. Empty states that tell the next step. At most what fits comfortably; "הצגת עוד".

## 4. "השבוע שלי" (replaces F)
Renamed everywhere: tab, title, links, guide, agent, demo. The next 7 days starting today (rolling), with arrows to later / earlier weeks and "היום".
- Phone first: a strip of 7 days on top (day letter, date, number of visits, today marked); below, the chosen day as a timeline by hour. "הבא בתור" stands out: the next visit, with how long until it.
- Each slot: hour, customer, address, job in a few words, "אבחון" or "עבודה", and two clear marks: "✓ מועד אושר" and the estimate's state ("✓ הצעה אושרה" / "הצעה מחכה לתשובה" / "הצעה לא אושרה" / "הצעה אחרי האבחון"). Pressing the slot opens its details and actions (job file, navigation to the address, WhatsApp, move, cancel, reminders, calendar file) in the app's existing sheet.
- Only approved visits. Above, only when there are any: "3 ביקורים מחכים לאישור", opening that tab in the customers screen.
- When setting or moving a visit to a time that touches another approved OR waiting visit, warn in one line (not blocking), since waiting ones are not in the schedule.
- Empty day / week: a short friendly line with the next step. Wider screens: 7 columns.
- Google Calendar connection: one quiet row at the end.

## 5. Macro consistency
Go through the whole flow after these changes: home ("today", news, what waits), opening a job (the message it sends), customer card, job file, stage logic (stage.js and the server's), notifications, push, SMS and e-mail texts, reminders, calendar sync, final bill, accessibility statement, privacy, terms, guide, about page, demo, video, README, PRD and the wiki. No leftover of: separate answers, "מועד אחר", "יש לי שאלה", "פגישות". Names of files and routes can stay. Old links and records from before this version must keep working.
Hooks: if a screen or file name that .claude/hooks or .githooks depend on changes, update the hook and its tests.

## 6. The agent is the compass (owner, 1.1.2027)
Wherever there is a quick button, the same thing can be done by talking to the agent, from that very spot.
- Every customer card, every slot and "הבא בתור" in "השבוע שלי", the declined / waiting / time-passed notices, the pending addition card and "מחכה לכם" on the home screen have, next to the quick buttons, one small round microphone button (44px or more, aria-label "לדבר עם הסוכן על דנה כהן"). It must not crowd the card at 320px.
- Contract between screens and agent: the button dispatches on `document` a CustomEvent `agent:open` with detail `{ customer_id, work_order_id, appointment_id, record_id }` (only what is known). frontend/js/agentbar.js listens, opens the conversation (or keeps the open one) with that subject, and the agent starts with one short sentence: what is going on with this customer and the one next step, for example "דנה כהן, ההצעה נשלחה לפני יומיים ואין תשובה. לשלוח שוב?". A "כן" then prepares the same action as the button.
- The subject given by the button is only context: what the professional says wins, and topic jumps work as always. A sensitive step still needs a press on the card.
- Without a microphone or with the agent off, the button offers typing, and the quick buttons keep working by themselves.
- The next step is decided in ONE place on the server, and the card, the home screen and the agent all read it from there. They can never say different things.
- The agent leads: after every saved step it says the next one; asked "מה עכשיו?" anywhere, it goes through what waits, the most urgent first, one thing at a time ("3 דברים מחכים לכם. נתחיל מדנה?"), and after finishing one it offers the next.
