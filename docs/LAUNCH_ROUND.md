# סבב ההשקה: הסוכן בתוך האפליקציה

עיקרון-העל והבהרתו ב-`CLAUDE.md`. המחקר (1.1.2027, Jobber, Housecall Pro, ServiceM8, Tradify, הנחיות ריבוי ערוצים של Amazon; רובו חומר של היצרנים, לא מחקר עצמאי): הלקוח מאשר מקישור בלי סיסמה ומכפתור אחד ברור; פשטות היא הסיבה הראשונה להישאר; מעקב אחרי הצעות שלא נענו הוא העזרה היזומה השימושית ביותר; לכל כפתור מקבילה בקול, ורשימות עוברים ביד ולא בקול.

## A. Screens (builder A)
1. **The agent does not overshadow.** On home it stays the big button (owner loves it). On every other screen it is ONE slim row (microphone, one short example that fits the screen, "להקליד"), at most ~64px high, so the screen's own content is seen first. It opens up only when used. Two microphones in one view must not look the same: the agent's, and a field's.
2. **Customer page:** the approve button is the clearest thing on the page (filled), decline the same size (outlined), a real gap between them. Update the rule in UX.md with the reason. The notifications card never appears while an answer is waiting; after answering it is one quiet line. Never a stronger button than the answer.
3. **My jobs (customer):** "הסרה מהטלפון" moves inside the job page, small; with at least one job the paste box is closed behind "הוספת עבודה"; notifications one line. Waiting jobs stand out, with what is asked and when.
4. **Gathered and shown:** walk through every field of `backend/app/services/agent/catalogue.py` and every action: where does it appear, at once, arranged? Known: visit length shown nowhere; "השבוע שלי" shows neither the visit note ("להביא סולם") nor the visit fee; customer e-mail only in the edit sheet. Show what helps to work, in the place it is needed; write the table in the report.
5. **Forgotten things, on the screen first:** the server rule `nextstep.py` also gives, when true, one line of fact for the card: no answer for 2 days or more ("מחכה כבר 3 ימים"), a visit that passed with nothing recorded after it, a finished visit without an estimate, an approved estimate without a time. Same facts the agent will speak. No new settings, no new notifications.
6. Empty states of every screen say what the screen is for and the one thing to do.
7. Finish what was left: e2e steps of the old screens, the two portal steps with "הקישור פג תוקף" (check if it is a real regression), "איך זה עובד" + guide item for the customer's app, demo customer steps, video scene, README, wiki, status.

## B. Agent (builder B)
1. **A partner, not a command receiver.** Opening on a screen: what it knows about this job in one sentence and one useful next step from the SAME `nextstep.py` line the card shows; "כן" prepares it. After a save: what is still missing for this job, once, never nagging. "מה עכשיו?" / "מה שכחתי?": the forgotten facts of A5 in order of importance, at most three, then one offer.
2. **Tidies speech into the file:** free talk on a job ("הייתי אצלה, הצינור סדוק, צריך להחליף, ארבע מאות, אני חוזר ביום חמישי") becomes the finding, the estimate draft and the visit, each in its place, one card at a time, nothing lost.
3. **Inside the existing architecture:** the same routes, rules, stages and approvals. It never skips a stage by itself, and says why something is not possible and what would make it possible.
4. **Does not overshadow:** after a save the screen behind refreshes and the changed thing is visible; when the screen already shows the answer, say it short. A reading of a long list opens the screen and gives the count and the first, not a recital. Agent off, offline or failing: every screen works fully; test it.
5. The product changes: `update_change` (PATCH /changes/{id}), fix and send again, show/send again/cancel what waits (addition, estimate, permission), `agent:open` with `{customer_id, work_order_id, appointment_id, record_id}`, one full message for everything waiting, msgPermission, visit fee in the move message, "השבוע שלי", board groups and counts, clash warning, "איך זה עובד", diagnosis on unless false (`brain.py`, `catalogue.py`), never approving for the customer. Facts on the customer's app (never promise a notification arrived).
6. All waiting missions of the deep exam run; add missions for 1, 2 and 4.

## C. Joint
Full suites, real-model sample within the budget, independent security review, dev deploy.

## D. The agent manages the process (owner, 1.1.2027)
One server rule, beside `nextstep.py`: `missing(stage, job, ...)` returns ordered items `{key, label, question, required, where}` of what this job (and the profile) still lacks at its current stage. Agent and screens both read it; no second list anywhere.
- New job: name, phone (both required), what the job is (required), job address, when. Diagnosis visit: time, visit fee (or none), what to bring. After the visit: what was found. Estimate: lines and prices (required), VAT known from the profile. Work: time, length; during: additions, notes. Finish: summary, unclosed additions. Profile: business name, phone, VAT mode, e-mail.
- Agent (B): one question at a time, required first; several answers in one breath are taken together; never asks what is known or was just declined ("אין לי", "אחר כך" → noted as missing for this job, asked again only at the stage that really needs it). When a stage is complete: says so in few words and offers the next step once. Overload or a change of subject always wins over the questions.
- Screens (A): on the job page one compact line/card "חסר להמשך" with at most the two most important items, each opens its field; gone when complete. Never a wall of warnings, never in the way of the main button.
- Tests: a whole job from a first sentence to closing by speech alone, with half-answers, "אין לי" and jumps; the same job by pressing alone; both end with the same data and the same screens.

## F. Acceptance of the round: the whole loop (owner, 1.1.2027)
The screens are the product; the agent is the mentor that improves how they are used. One table, filled from a real run (browser, professional and customer side by side), for each stage: inquiry, diagnosis, estimate, work, addition, move/cancel, finish:

| stage | what the customer got (message, page, app): right and complete | the answer came back and where it appeared, without a reload | what the screen puts first now | guidance line | what the agent says | all three agree |

Variants: approved, declined, no answer for days, time passed, fixed and sent again, diagnosis visits off, customer with no estimate yet, two jobs of one customer. Any cell that fails is fixed before the trial. The run is an automated test (`frontend/tests/loop.e2e.mjs`), not only a manual check.

Adaptive screens: home, board, job and "השבוע שלי" choose what comes first from the same server rules (an answer that arrived, a visit in the next hours, what is overdue, what is missing). No setting, no moving of things while the person is reading.
## E. An active guide from the first minute (owner, 1.1.2027)

The owner's words: the agent knows the app inside out, guides and accompanies actively from setting up the profile through everyday work on every screen, answers "what should I do?", takes the person to the right screen, and says what has to be done according to what has accumulated in the app.

1. **One source.** What to do comes only from the server rules: `missing.py`, `nextstep.py` (fact, action), today's visits, answers that arrived. One function `guide(owner, screen, ids)` orders them: answers that arrived since the last visit, a visit close in time, forgotten facts, what is missing on this screen, otherwise "הכול מסודר" and one useful idea (open a job). Deterministic, no model call, never invented.
2. **Speaks first.** Opening a screen: the slim agent row shows ONE written line from `guide` ("משה אישר את ההצעה. לקבוע מועד?") with one button that does it. It does not open by itself, does not play sound and does not use the microphone or the paid voice until pressed. Pressed, or a conversation is started: the agent opens with that line and question, not with "איך אפשר לעזור". Dismissed ("לא עכשיו"): quiet about that item until something changes in it, on all screens.
3. **Everyday conversation.** "מה צריך לעשות?", "מה הצעד הבא?", "מאיפה מתחילים?", "מה דחוף?", "מה מחכה לי?", "סיימתי, מה עכשיו?": at most three things in order, then offers to do the first. After each completed thing: the next one, once.
4. **Knows the app.** A compact, versioned knowledge text (`services/agent/appguide.py`): every screen, what is on it, every action, where its button is, what the customer sees, and the rules (one answer for everything, why a stage is blocked, diagnosis switch, links 14 days, the customer's app, notifications, calendar, privacy). "איפה…", "איך…", "למה לא…", "מה זה…": short answer, and opens the right screen on the right place. What the app does not do: says so and gives the nearest thing it does. A test fails when a screen or action exists in the catalogue/route list without an entry in the guide.
5. **First days.** New professional: after the short explanation the agent leads the profile, one question at a time (required first, "אחר כך" allowed), then offers the first job. First time on each screen: one line of what it is for, once. Never again after that.
6. **General business questions** ("איך להגיד ללקוח שהמחיר עלה?", "מה כדאי לרשום בהצעה?"): short practical help inside what the app does, and offers the matching action. Tax, law, prices of the market: says it is not its field and points to an accountant/lawyer, never invents a figure.
7. **Limits.** Encourages, never pressures: one offer each time, respects "לא" and "אחר כך". Sending, money, cancelling, deleting and closing still need a press. Everything it says to do is also visible and can be pressed on the screen.
