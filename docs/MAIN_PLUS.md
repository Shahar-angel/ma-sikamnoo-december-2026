# הגרסה החדשה: MAIN ועליה השיפורים שהצליחו

החלטות בעל המוצר, ליל 1.1.2027 (גוברות על כל מסמך קודם):
1. **הסוכן יורד לגמרי.** אין שיחה, אין פס, אין "הסוכן", אין שורות הכוונה ואין מיקרופונים ליד לקוחות. "זה יומרני, והורס את הדינמיקה הטבעית."
2. **הבסיס הוא MAIN.** מסכי ההקלטה, הכרטיס שבודקים ("נכון" / "לתקן") והזרימה חוזרים להיות בדיוק כמו ב-MAIN.
3. **פרופיל: כמו ב-MAIN.** ההקלטה הכללית ממלאת שם, שם עסק וטלפון בלבד. האימייל בשדה נפרד, באנגלית, בהקלדה או בכפתור הקלטה משלו (גם אימייל איש הקשר לנגישות). (החלטה 2.1.2027, מחליפה את "הקלטה אחת ממלאת גם אימייל")
4. **הסבר קצר בכניסה הראשונה** נשאר, ואפשר לפתוח אותו שוב מהתפריט. בלי הסוכן.
5. **דף הבית** כמו ב-DEV, בלי הסוכן ובלי "חדש מהלקוחות" והחיווי על הודעות שנקראו.
6. **לקוחות = שליפה מהירה:** חיפוש גדול בהקלדה או בהקלטה שמסנן תוך כדי כתיבה, כפתורים מהירים לכל לקוח (חיוג, וואטסאפ, ניווט, תיק), מתחתיו רק מי שמחכה לבעל המקצוע ממש, וכל השאר מאחורי "כל הלקוחות".
7. **"השבוע שלי" כיומן עם שעות.** רק ביקורים שאושרו.
8. **צד הלקוח נשאר, עם הסנכרון** (`docs/CUSTOMER_SYNC.md`).
9. **וואטסאפ:** כל הסיכום בהודעה, ובסופה קישור לדף עם שני כפתורים: מאשר או לא מאשר.
10. סביבת הניסויים בלבד. `main` לא משתנה בלי אישור מפורש.
11. **ביקורי אבחון כבויים כברירת מחדל,** כמו ב-MAIN. בחירה שכבר נשמרה לא משתנה. (2.1.2027)
12. **"יציאה" תמיד הפריט האחרון והנמוך ביותר בתפריט,** בכל מסך. (2.1.2027)
13. **ההסבר, "איך זה עובד" והמדריך מתארים בדיוק את הגרסה:** הקלטה, בדיקת הכרטיס, שליחה בוואטסאפ, אישור הלקוח בקישור, מסך הלקוחות המהיר ויומן השבוע. ביקורי אבחון מוזכרים רק כאפשרות שאפשר להפעיל. (2.1.2027)

גרסת הסוכן הקולי קפואה בענף `archive/voice-agent`. לא מוחקים דבר מענפים אחרים.

## How to build it
The branch `feature/main-plus` starts from main's tree, and already has dev's history (merge -s ours), so it merges into dev later without conflicts. Bring over: `git checkout origin/dev -- <path>` for files with nothing of the agent; for mixed files start from MAIN's and port by hand. The sync work is on `feature/customer-sync` (two commits and a wip demo commit); port its non-agent parts.

**Never bring over:** `backend/app/services/agent/*`, `services/live.py`, `api/agent.py`, `api/live.py`, `agents/agent_model.py`, `frontend/js/agentbar.js`, `agentcard.js`, `tools/agent-exam`, `test_agent*.py`, `agent_helpers.py`, `test_live.py`, `live.e2e.mjs`, `agent-screens.e2e.mjs`, `docs/AGENT_SCENARIOS.md`, `VOICE_AGENT_PLAN.md`, `VOICE_TRIAL.md`, every LIVE_* setting, `agent_internal`, the agent CSS, the frame/shell, `agentMic`, `withMic`'s microphone. What is pure job logic and lives there (`flow.py`: flow_of, latest_estimate; what nextstep/missing need) moves to `backend/app/services/`.
All migrations of dev stay byte for byte, `20261230120000_agent.sql` too: they already ran on the DEV database. Unused columns are harmless.

**From dev, keep working exactly as there:** messaging (SMS/e-mail, off by default), Google Calendar mail, one answer for the whole request, resend / fix and resend / update / cancel of what waits, notification choice in the profile, customer app, week, about/start/stop pages, privacy, security fixes, drafts, liveRefresh.

## Screens
- **Recording (all screens):** MAIN's `agent.js` behaviour and look (big button at home, the typing box, the card). Bring only real bug fixes from dev. User-facing words never say "הסוכן" ("הסוכן הבין" becomes "זה מה שהבנו"). Check every string, page, demo and message.
- **Profile:** MAIN's screen plus dev's fields (notification choice, defaults). The one recording fills name, business and phone, in one breath and in any order; business names of several words and a business said before the name must be read. The e-mail fields keep their own English recording button. Diagnosis visits: off for a new profile (migration `20270104090000_diagnosis_default_off.sql`; `20270101100000` stays byte for byte; saved choices stay). No invented values.
- **Messages are always seen.** In the owner's trial "✓ הפרטים נשמרו" appeared at the top of a long screen while the button is at the bottom, so they thought nothing was saved. Solve it once for every screen: the status and error line is always visible (for example sticky under the top, never covering the focused field), and near the save button in the profile. When a save is refused: the count, the first field's message, focus and scroll to it, and every wrong field marked. Test on a 360x740 viewport that the message is inside the viewport after saving.
- **Home:** greeting, date, the big recording, then dev's overview figures, "מחכה לכם" (at most 3) and "היום שלך". Remove newsBox and its "סימון כנקרא". Nothing else new.
- **A customer's answer** shows: as the state line of the customer in the urgent part of the customers screen and at home's "מחכה לכם" when it needs an action, on the job itself, and as a phone notification for whoever turned it on. An approval that needs nothing is visible on the job and, when it is a visit, in the calendar. No read/unread anywhere. Keep the server's tables and the push.
- **Customers (fast retrieval):**
  1. One large field: "שם, טלפון, כתובת או עבודה" with a recording button. Filters while typing (from the first character, debounced; the recorded text runs at once). Match name, phone digits, address and job title, also in the middle of a word; best matches first; tolerate Hebrew prefixes in a recorded sentence ("תמצא לי את דנה מרעננה" finds Dana in Raanana) and a wrong final letter. An empty result says so and offers a new job with that name.
  2. A result row: name, one line (the job and where it stands), and four quick buttons with icon and word: חיוג, וואטסאפ, ניווט, תיק. At least 44px, working at 320px.
  3. With an empty field: "מחכים לך" only real actions, at most 5, each with one sentence and one button for the step; when there are none, one calm line.
  4. "כל הלקוחות (N)" closed by default: alphabetical, pages as today, a small filter of state (all, waiting for the customer, at work, finished).
  No tabs, no money figures here.
- **Week as a calendar:** real hour grid. Phone: the day strip and the chosen day as an hour timeline; from about 900px all seven days side by side. Blocks placed by start and length, overlaps side by side, hours from the earliest visit or 07:00 to the latest or 19:00, a line for now, today marked, opens on today and near now. Approved visits only; the one line that says how many wait stays. Press on a visit opens the same actions as today. A press on an empty hour does nothing. A real list structure for screen readers, full keyboard use, 320px and 200% zoom.
- **Customer's side:** as on feature/customer-sync. The professional's customer page keeps "האפליקציה של הלקוח". Check the iPhone text.
- **First-use explanation:** three short steps (מקליטים, בודקים, שולחים בוואטסאפ והלקוח מאשר בקישור), the fast customers screen, the week calendar, and diagnosis visits as an option. Shown once, and "איך זה עובד" in the menu, above "יציאה".

## Also update
CLAUDE.md (section 9 and the product principle: done by the lead, do not touch), docs (PRD, UX, API_SPEC, DATABASE_SCHEMA, DEPLOYMENT, LLM_REQUIREMENTS, CUSTOMER_APP, CUSTOMER_SYNC where they mention the agent), docs/guide.html, README, the demo and its images, the video sources where they show the agent, wiki. Remove dead CSS.

## Tests
Port dev's tests that are not the agent's. New: profile recording (business names of several words, before the name; no invented values), menu order, visible messages, customer search (Hebrew variants), calendar layout (overlap, long visit, before 07:00, after 19:00, midnight, clock change), home without news, no word "סוכן" in any user-facing screen, page or message, sync (section 5 of CUSTOMER_SYNC.md), two sides in two browser contexts through the whole job.
