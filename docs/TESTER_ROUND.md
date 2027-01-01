# Tester round (1.1.2027): plan approved by the owner

Owner's words: make it easy for the professional's customer: all the information already in the WhatsApp message. Decision (owner, 1.1.2027): **one approval link at the end of the WhatsApp message; it opens a short page with two buttons (approve / decline); the answer is recorded by itself.** No WhatsApp Business API, no "the professional records the answer".

Current design language stays exactly as it is (the owner loves it). Plain Hebrew for a non-technical tradesperson. Mobile first, 320px, a11y 0 violations.

## A. First-use explanation
One short, designed screen on the very first use: what the app does and how to work with it, in 3-4 steps with small pictures in the app's own style (talk to the agent -> a card appears, press "נכון" -> send to the customer in WhatsApp -> the customer approves, all stays in the job file). One primary button "מתחילים", one quiet "דילוג". Shown once (new user with no customers; remembered on the device, no migration), and can always be opened again from the menu ("איך זה עובד"). Must not delay or block the profile step, and not be heavy.

## B. Fewer options for the customer (portal.js + API)
- Estimate, addition, permission: only approve / decline. Remove "יש לי שאלה" everywhere, including on updates inside the overrun ("ראיתי" stays).
- Visit: only "מאשר" / "לא מאשר". Remove "מועד אחר" and the date picker. The server stops offering and accepting other_time and new questions from the portal (clear error for an old open page; old records keep displaying correctly on both sides).
- After a declined visit, the professional sees clearly that it was declined and has one button to set a new time.
- The optional e-mail field on a visit: keep it only if it does not distract; put it after the answer, not before.
- One press approves (no second confirmation step). The button itself states what is approved, with the amount: "מאשר/ת, ₪2,832". The server check of the exact version and view_hash stays.

## C. WhatsApp message = the full approval (messages.js)
- Every message that asks for an approval holds the SAME information, the same split and the same order as the approval page: each item with its kind and price, subtotal when there is VAT, VAT with its rate, total, unknown amounts, agreed overrun ("ייתכן שינוי עד ..."), visit kind, weekday+date+hour, address, visit fee, additional time, for an addition also the amount approved so far and the updated total; for a permission: what for, up to how much, conditions. One source for the wording where possible, and a test that fails when the page shows a field the message lacks.
- Well laid out for WhatsApp: short lines, blank lines between parts, *bold* headings and total. Check length: wa.me links must still work with a long list (find the safe limit, and shorten sensibly, never the total or the link).
- Ends with one line ("לאישור או דחייה, לחיצה אחת:") and the link alone on the last line.
- The page opened from the link is short: what is waiting for an answer first, with the total and the two buttons visible without scrolling on a phone; the items below or folded ("הפירוט המלא"), since the customer already read them. After the answer: one clear sentence, no more buttons. Approved already: it says so, nothing to press again. The other screens of the page (bill, progress, final bill) stay.

## D. (the owner's list skipped this letter)

## E. Customers screen by status (customers.js, customers API)
Groups with a heading and a count, in the order of what needs the professional: "מחכה לכם" (customer declined, no visit set, estimate not sent yet, visit passed), "מחכה ללקוח" (estimate / addition / visit / permission sent, no answer), "בעבודה" (approved or in progress, or visit ahead), "הסתיים" (done or no active job, folded). Every row says in a few words why it is there ("הצעת מחיר נשלחה, אין תשובה"). Reuse the existing status logic; do not invent a second one. Computed on the server over ALL customers (own rows only, RLS), few queries, with "הצגת עוד" per group. Search stays.

## F. Visits screen, visual week (appointments.js, appointments API)
A week at a glance: days of the week with dates, today marked, visits placed by day and hour, readable on a phone (for example a 7-day strip with the number of visits + the chosen day's timeline; wider screens show all 7 days). Previous / next week, "היום". Opens on today. Each visit: hour, customer, address, job, visit kind, and the estimate's state: "הצעה אושרה" / "הצעה מחכה לאישור" / "הצעה נדחתה" / "עוד אין הצעה". ONLY visits the customer approved (status confirmed). One quiet line above, only when relevant: "3 ביקורים מחכים לאישור הלקוח", linking to that group in the customers screen, so they are not lost. All existing actions stay (move, cancel, reminders, calendar file, Google). Not a picture only: real list semantics for a screen reader, keyboard, no information by colour alone.

## G. An addition that was sent and not answered yet (stageview.js, jobactions.js)
Found cause: money3() in stageview.js returns null when there are no approved lines, so the pending addition is invisible; and even when shown there is no action on it. Right: a clear card "תוספת שנשלחה, מחכה לאישור הלקוח" on the customer card and the job file, in every job state, with its items, VAT, total and when it was sent, and three actions: "שליחה שוב", "עדכון", "ביטול התוספת" (asks once). Update: the same sheet, filled with what was sent; saving sends a new version and the old one can no longer be approved (the old link shows the new one). No moment in which the addition is lost if the network drops in the middle, and never two live additions. Money rules stay in the database. Same check for a pending estimate and a pending permission: seen, and can be cancelled.

## Limits
- Do NOT edit backend/app/services/agent/** or frontend/js/agentbar.js, agentcard.js: another builder works there. If a new data-changing route needs a mapping for the agent (test_agent.py fails otherwise), list it in the hand-back with the exact action needed.
- No new dependency. A migration only if really needed (then also RLS, tests, and say so clearly in the hand-back).
