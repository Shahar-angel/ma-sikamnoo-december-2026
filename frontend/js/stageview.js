// The job as ONE stage at a time (customer card and job file share it): the stage line, the screen of the CURRENT stage with ONE primary action that moves the job on,
// and everything earlier under "שלבים קודמים" (closed, and openable: visits can be moved, notes added). Nothing of another stage competes with the current one.
// The estimate is its own screen ("שליחת הצעת מחיר"): the current stage after a diagnosis visit, and reachable from the earlier stages as one history step (back returns).
import { announce, el } from "./dom.js";
import { approvals, det } from "./jobview.js";
import { addressSheet, changeSheet, estimatePanel, finishSheet, fixSheet, lineRows, noteForm, rescheduleSheet, resendButton, startSheet, summaryMsg } from "./jobactions.js";
import { base, step } from "./steps.js";
import { STAGE_NAMES, VISIT_BUTTON, visitKindFor } from "./stage.js";
import { sendForApproval, visitSheet, waLinkNode, waUrl } from "./visit.js";
import { waitingCards } from "./waiting.js";
import { APPT_KIND, fmtD, money, newWindow, q, row, stateTag, withMic } from "./ui.js";

let cur = null, forced = false, mounted = false; // the freshest data; "the estimate screen was opened from an earlier stage"; the base history entry exists

// host: where it is drawn. ctx: { w, cust, flow, est, appts, events, bill, agreements, parts, again, top: [nodes], bottom: [nodes], page: "card" | "job" }
export function mountStage(host, ctx) {
  cur = { ...ctx, host };
  if (!mounted) { base(() => { forced = false; draw(); }); mounted = true; }
  draw();
}
// a page that leaves the screen (history, another page of the app): the next mount starts from its own entry
export const resetStage = () => { mounted = false; forced = false; };

function draw() {
  const c = cur;
  if (!c) return;
  const body = forced ? [stageLine(c.flow, "estimate"), backLink(), estimatePanel({ w: c.w, cust: c.cust, est: c.est, saved: leaveEstimate, revised: hasRejected(c) })] : [stageLine(c.flow), notice(c), ...waitingCards(c), ...panel(c)];
  const parts = body.filter(Boolean);
  if (!forced) parts.push(...[c.page === "job" ? gapLine(c, parts) : null, previous(c)].filter(Boolean));
  c.host.replaceChildren(...c.top, ...parts, ...c.bottom);
  // the agent's one-line hint (the slim row) fits the stage of the job on the screen
  const eg = document.querySelector(".vc-eg");
  if (eg) eg.textContent = `אפשר לומר: "${HINT[forced ? "estimate" : c.flow.key === "work" && c.w.status !== "in_progress" ? "ready" : c.flow.key]}"`;
}
// the estimate was saved or sent: leave its screen the way the browser's back would, then show the job as it is now
function leaveEstimate() {
  const c = cur;
  if (forced) { addEventListener("popstate", () => c.again(), { once: true }); history.back(); } else c.again();
}
const hasRejected = (c) => (c.agreements || []).some((a) => a.status === "rejected"); // an estimate after a rejected one is "מעודכנת"
const openEstimate = () => step(() => { forced = true; draw(); });
function backLink() {
  const b = el("button", { type: "button", class: "link", id: "est-back" }, "חזרה");
  b.addEventListener("click", () => history.back());
  return b;
}

const HINT = { inquiry: "ביקור אבחון מחר בעשר", diagnosis: "הצעה 500 שקל", estimate: "הצעה 500 שקל", ready: "מחר בעשר", work: "יש תוספת", done: "סיימתי" };

// ---- the stage line ----
export function stageLine(flow, at = flow.key) {
  const i = flow.keys.indexOf(at);
  const ol = el("ol", { class: "stages", "aria-label": "שלבי העבודה" }, ...flow.keys.map((k, n) => el("li", { class: n < i ? "done" : "", ...(n === i ? { "aria-current": "step" } : {}) },
    el("span", { class: "dot", "aria-hidden": "true" }, n < i ? "✓" : String(n + 1)), STAGE_NAMES[k],
    el("span", { class: "sr" }, n < i ? " (הושלם)" : n === i ? " (השלב הנוכחי)" : " (עוד לא)"))));
  ol.style.setProperty("--n", String(flow.keys.length)); // not an inline style attribute: the page's CSP refuses those
  return el("section", { "aria-label": "התקדמות" }, ol);
}

const btn = (id, text, cls, fn) => { const b = el("button", { type: "button", class: `btn ${cls} block noprint`, id }, text); b.addEventListener("click", () => fn(b)); return b; };
const live = (appts) => appts.filter((a) => a.status !== "cancelled" && a.status !== "declined");
const heading = (text, id = "now-h") => el("h2", { id }, text);

// the visit waits for the customer: send it again (the portal link is made fresh)
function resendVisit(c) {
  const proposed = live(c.appts).filter((a) => a.status === "proposed" && Date.parse(a.starts_at) > Date.now()).sort((x, y) => Date.parse(x.starts_at) - Date.parse(y.starts_at))[0];
  if (!proposed) return null;
  const send = el("button", { type: "button", class: "btn secondary block", id: "send-wa" }, "שליחה ללקוח לאישור בוואטסאפ"), box = el("div", { class: "form" }, send);
  send.addEventListener("click", async () => {
    send.setAttribute("aria-disabled", "true");
    try { const link = await sendForApproval({ woId: c.w.id, phone: c.cust.phone, name: c.cust.full_name, appt: proposed, address: c.w.address || c.cust.address }); box.append(waLinkNode(link)); announce("וואטסאפ נפתח עם הודעה ללקוח"); }
    catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { send.removeAttribute("aria-disabled"); }
  });
  return box;
}

const schedule = (c, kind, cls = "primary") => btn("set-visit", VISIT_BUTTON[kind], cls, (b) => visitSheet({ woId: c.w.id, phone: c.cust.phone, name: c.cust.full_name, address: c.w.address || c.cust.address, opener: b, saved: c.again, kind }));
const sheetBtn = (c, id, text, sheet, cls = "secondary") => btn(id, text, cls, (b) => sheet({ w: c.w, cust: c.cust, opener: b, saved: c.again }));
const actions = (...nodes) => el("div", { class: "form stage-actions", role: "group", "aria-label": "מה הלאה" }, ...nodes.filter(Boolean));

// ---- the customer said no, or did not answer in time: said once, above the stage, with the one next step and a WhatsApp to the customer ----
function notice(c) {
  if (c.w.status === "completed" || c.w.status === "closed") return null;
  const replaced = (a) => c.appts.some((b) => b.id !== a.id && b.kind === a.kind && b.status !== "cancelled" && b.status !== "declined" && Date.parse(b.created_at) > Date.parse(a.created_at));
  const declined = c.appts.filter((a) => a.status === "declined" && !replaced(a)).at(-1) || null;
  const late = c.appts.find((a) => a.status === "proposed" && Date.parse(a.starts_at) <= Date.now()) || null;
  if (!declined && !late) return null;
  const est = declined && c.est?.status === "rejected" ? c.est : null;
  const wa = waUrl(c.cust.phone, `שלום ${c.cust.full_name}, `);
  const head = declined ? "הלקוח לא אישר" : "המועד עבר";
  const say = declined ? (est ? "את המועד ואת ההצעה." : "את המועד.") : "הלקוח לא ענה לפני מועד הביקור. צריך לקבוע מועד חדש.";
  const next = declined
    ? btn("fix-send", "תיקון ושליחה שוב", "primary", (b) => fixSheet({ w: c.w, cust: c.cust, appt: declined, est, opener: b, saved: c.again }))
    : btn("new-time", "קביעת מועד חדש", "primary", (b) => rescheduleSheet({ w: c.w, cust: c.cust, appt: late, address: c.w.address || c.cust.address, opener: b, saved: c.again }));
  return el("div", { class: "card job-notice", role: "group", "aria-labelledby": "notice-h" }, el("h2", { id: "notice-h" }, head), el("p", {}, say),
    actions(withMic(next, { customer_id: c.w.customer_id, work_order_id: c.w.id, appointment_id: (declined || late).id }, c.cust.full_name), wa ? el("a", { class: "btn secondary block", id: "notice-wa", href: wa, target: "_blank", rel: "noopener" }, "וואטסאפ ללקוח", newWindow()) : null));
}

// ---- what is still missing, after the stage's own button and never in its way: at most two, each opens its place. The list is the server's (services/missing.py) ----
function gapLine(c, shown) {
  // what the card's own main button already does is not said again
  const main = shown.map((n) => n.querySelector?.(".btn.primary")?.id).find(Boolean);
  const done = new Set([{ "set-visit": "visit", "new-time": "visit", "next-estimate": "estimate", "es-send": "estimate", "es-calc": "estimate", "es-save": "estimate", "next-finish": "finish" }[main], c.flow.key === "estimate" ? "estimate" : null]);
  const seen = new Set(), items = (c.w.missing || []).filter((i) => !done.has(i.where) && !seen.has(i.where) && seen.add(i.where)).slice(0, 2); // one button for one place
  if (!items.length) return null;
  const open = (i, b) => {
    const args = { w: c.w, cust: c.cust, opener: b, saved: c.again };
    if (i.where === "visit") visitSheet({ woId: c.w.id, phone: c.cust.phone, name: c.cust.full_name, address: c.w.address || c.cust.address, opener: b, saved: c.again, kind: i.key === "work_time" ? "work" : "diagnosis" });
    else if (i.where === "finish") finishSheet(args);
    else if (i.where === "job") addressSheet(args);
    else if (i.where === "estimate" && c.flow.key !== "estimate") openEstimate();
    else {
      const node = c.host.querySelector(i.where === "note" ? "[id^=nh-]" : i.where === "estimate" ? "#est-h" : ".waiting-card h2, #next-change");
      if (!node) return changeSheet(args);
      for (let d = node.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
      const target = i.where === "note" ? node.parentElement.querySelector("textarea, input") : node;
      if (!target.matches("button, input, textarea")) target.tabIndex = -1;
      target.focus(); target.scrollIntoView({ block: "center" });
    }
  };
  return el("div", { class: "gaps noprint", role: "group", "aria-labelledby": "gaps-h" }, el("h2", { id: "gaps-h" }, "חסר להמשך"),
    ...items.map((i) => btn(`gap-${i.key}`, i.label, "secondary", (b) => open(i, b))));
}

// ---- the screen of the current stage ----
function panel(c) {
  const f = c.flow, kind = visitKindFor(f);
  const sec = (label, ...kids) => el("section", { class: "stage-panel", "aria-labelledby": "now-h", role: "group" }, heading(label), f.key === "inquiry" || c.page === "job" ? null : el("p", { class: "mut" }, c.w.title), ...kids.filter(Boolean));
  const unseen = c.w.pending?.includes("unseen_update") ? el("p", {}, stateTag("hold", "עדכון שהלקוח עוד לא ראה")) : null;
  if (f.key === "inquiry") {
    const e = c.est && c.est.status === "draft" ? c.est : null;
    return [sec("פנייה: מה הצעד הבא?", el("p", { class: "mut" }, c.w.title),
      e ? el("p", {}, "הצעת מחיר מוכנה מהשיחה הראשונה: ", money(e.total_amount), ". היא עוד לא נשלחה ללקוח.") : null, f.diag ? el("p", {}, "אין מועד לביקור. אפשר לקבוע ביקור אבחון.") : f.skipped ? el("p", {}, "אין מועד לביקור. אפשר לשלוח את ההצעה, או לקבוע ביקור אבחון.") : e ? null : el("p", {}, "עוד לא נשלחה הצעת מחיר."), c.parts.opening,
      f.diag ? actions(schedule(c, "diagnosis"), btn("next-estimate", "בלי ביקור אבחון: שליחת הצעת מחיר", "secondary", openEstimate), resendVisit(c))
        : actions(btn("next-estimate", "שליחת הצעת מחיר", "primary", openEstimate), f.skipped ? schedule(c, "diagnosis", "secondary") : null, resendVisit(c)))]; // a draft estimate = the diagnosis was skipped; a visit can still be set
  }
  if (f.key === "diagnosis") {
    // the visit's own state decides the primary action: an answered, future visit -> the estimate; waiting or moved -> set the time again (or send it again while it is still ahead)
    const a = c.parts.diagAppt, st = a?.status, ahead = a && Date.parse(a.starts_at) > Date.now(), asked = st === "change_requested", waiting = st === "proposed";
    const say = asked ? "הלקוח ביקש מועד אחר" : waiting ? "ממתין ללקוח" : null;
    const again = asked || (waiting && !ahead); // a new time has to be set; a proposal still ahead is just sent again
    return [sec("אבחון: הביקור אצל הלקוח", c.parts.diag, say ? el("p", {}, stateTag(asked ? "act" : "hold", say)) : null, note(c, st === "confirmed" ? a : null),
      actions(again ? schedule(c, "diagnosis") : null, btn("next-estimate", "שליחת הצעת מחיר", again ? "secondary" : "primary", openEstimate), resendVisit(c)))];
  }
  if (f.key === "estimate") {
    return [el("section", { class: "stage-panel", "aria-label": "שליחת הצעת מחיר" }, estimatePanel({ w: c.w, cust: c.cust, est: c.est, saved: c.again, revised: hasRejected(c) }))];
  }
  if (f.key === "work") {
    const started = c.w.status === "in_progress", workAppt = live(c.appts).some((a) => a.kind === "work");
    const approved = c.page === "card" ? money3(c.bill) : null;
    const primary = started ? sheetBtn(c, "next-finish", "סיום העבודה", finishSheet, "primary")
      : workAppt ? sheetBtn(c, "start-work", "התחלת העבודה", startSheet, "primary") : schedule(c, "work");
    const second = [!started && !workAppt ? sheetBtn(c, "start-work", "התחלת העבודה עכשיו", startSheet) : null, !started ? sheetBtn(c, "next-finish", "סיום העבודה", finishSheet) : null, sheetBtn(c, "next-change", "תוספת", changeSheet),
      !c.est ? btn("next-estimate", "שליחת הצעת מחיר", "secondary", openEstimate) : null];
    return [sec(started ? "עבודה: בביצוע" : c.est?.status === "approved" ? "עבודה: ההצעה אושרה" : "עבודה: מוכנים להתחיל", approved, ...approvals(c.bill, c.agreements), c.page === "job" ? c.parts.bill : null, c.parts.work, note(c, c.parts.workAppt), unseen, actions(primary, ...second, resendVisit(c)))];
  }
  // done
  const fb = c.events.find((e) => e.source_reference === "feedback");
  const after = actions(resendButton({ id: "resend-summary", text: "שליחת הסיכום ללקוח בוואטסאפ", w: c.w, cust: c.cust, body: summaryMsg(c.w) }), c.page === "card" ? newJob(c) : null);
  const finished = el("a", { class: "item job-row", id: "done-row", href: `/pages/job.html?${q({ id: c.w.id })}` }, el("span", { class: "name" }, `${fmtD(c.w.completed_at || c.w.opened_at || c.w.created_at)} · ${c.w.title}`),
    el("span", { class: "sub" }, "סכום סופי: ", money(c.bill.grand_total ?? c.bill.total), " · הסתיים"));
  return [sec("סיום: העבודה הסתיימה", c.page === "card" ? finished : c.parts.bill, c.parts.summary,
    fb ? el("div", { class: "card", role: "group", "aria-labelledby": "fb-h" }, el("h3", { id: "fb-h" }, "משוב הלקוח"), stateTag("ok", "הלקוח כתב"), el("p", { class: "said" }, fb.description.replace(/^משוב הלקוח: /, "")))
      : el("p", { class: "mut" }, "הלקוח עוד לא כתב משוב."), after)];
}

// the card's one summary of the money: what is approved, what waits for the customer, the total if it is approved (the engine's numbers)
function money3(bill) {
  if (!bill?.lines?.length && !Number(bill?.total)) return null;
  const rows = [el("li", { class: "rrow wrap" }, el("span", {}, "סכום מאושר"), el("span", {}, money(bill.total), " ", stateTag("ok", "הלקוח אישר")))];
  for (const x of (bill.changes || []).filter((y) => y.basis !== "rejected")) rows.push(el("li", { class: "rrow wrap" }, el("span", {}, `תוספת: ${x.description}`), el("span", {}, money(x.amount), " ", x.basis === "pending" ? stateTag("hold", "ממתין לאישור") : stateTag("ok", "אושר"))));
  if (Number(bill.pending_total)) rows.push(row("סך הכול אם יאושר", money(bill.grand_total), "total"));
  return el("ul", { class: "receipt" }, ...rows);
}

function newJob(c) {
  const b = el("button", { type: "button", class: "btn primary block", id: "new-job" }, "עבודה חדשה");
  b.addEventListener("click", () => location.assign(`/pages/open.html?${q({ customer: c.w.customer_id })}`));
  return b;
}

// a note for a visit that has passed (what was there, internal or shown to the customer)
const note = (c, appt) => (appt && Date.parse(appt.starts_at) < Date.now() && !c.events.some((e) => e.source_reference === `visit_note:${appt.id}`) ? noteForm({ w: c.w, appt, kindName: APPT_KIND[appt.kind] || "ביקור", saved: c.again }) : null);

// ---- earlier stages: closed, each openable ----
function previous(c) {
  const f = c.flow, before = f.keys.slice(0, f.index);
  // the first stage has nothing before it: only what happened, if anything did
  if (!before.length) return c.page === "job" && c.events.length ? c.parts.timeline : null;
  const inner = [];
  for (const k of before) {
    if (k === "inquiry") inner.push(c.parts.opening);
    else if (k === "diagnosis") inner.push(det(STAGE_NAMES[k], [c.parts.diag, note(c, c.parts.diagAppt)].filter(Boolean)));
    else if (k === "estimate") {
      const e = c.est;
      inner.push(det(STAGE_NAMES[k], e ? [stateTag(e.status === "approved" ? "ok" : e.status === "rejected" ? "act" : "hold", { approved: "הלקוח אישר", rejected: "הלקוח דחה", pending: "נשלחה, ממתינה לתשובה", draft: "טיוטה" }[e.status] || e.status), el("ul", { class: "receipt" }, ...lineRows(e))] : [el("p", { class: "mut" }, "לא נשלחה הצעת מחיר.")]));
    } else if (k === "work") inner.push(det(STAGE_NAMES[k], [c.parts.work, c.parts.bill, c.parts.updates].filter(Boolean)));
  }
  if (c.page === "job") inner.push(c.parts.timeline); // the card is for the stage; what happened in order lives in the job file
  const d = det("שלבים קודמים", inner.filter(Boolean));
  d.id = "prev-stages";
  return d;
}
