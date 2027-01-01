// The parts of one job, shared by the job file and the customer card: what was agreed at opening, the bill, the visits, the updates to the customer, the story in order.
// Every amount comes from the server (agreement / bill routes); this file never adds. Each part is a closed disclosure (details/summary: keyboard and screen-reader friendly).
import { api, download } from "./api.js";
import { announce, el } from "./dom.js";
import { det } from "./disc.js";
import { rescheduleSheet } from "./jobactions.js";
import { billList, hasBill } from "./billview.js";
import { APPT_KIND, APPT_STATUS, bdi, fmtD, fmtDT, money, row, stateTag, lasts, rate, grp } from "./ui.js";
import { VISIT_KIND } from "./visit.js";

const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
// plain Hebrew for the timeline: never the raw event code
const EVENT = { initial_diagnosis: "אבחון", original_agreement: "סוכם", price_documentation: "נרשם מחיר", customer_communication: "שיחה עם הלקוח", new_finding: "נמצא משהו חדש",
  change: "נוספה תוספת", approval: "הלקוח אישר", file: "נוסף קובץ", work_progress: "התקדמות בעבודה", completion_summary: "העבודה הסתיימה", correction: "תיקון", system: "עדכון", appointment: "פגישה" };

// green, at the top of the card and the job file: what the customer approved (the estimate, each addition with its date)
export function approvals(bill, agreements = []) {
  const out = agreements.filter((a) => a.status === "approved" && a.is_estimate !== false).slice(0, 1).map(() => el("p", { class: "ok-banner", role: "status" }, "✓ הלקוח אישר את הצעת המחיר"));
  for (const c of (bill?.changes || []).filter((x) => x.basis === "approved")) out.push(el("p", { class: "ok-banner", role: "status" }, `✓ הלקוח אישר את התוספת: ${c.description}${c.decided_at ? ` · ${fmtD(c.decided_at)}` : ""}`));
  return out;
}

export { det };

// the database writes "סכום 1392.40 ILS" and "עלות ביקור 118.00" into its events: shown as ₪1,392.40 and ₪118
const shekel = (t) => t.replace(/(\d+(?:\.\d+)?) ILS\b/g, (_, n) => `₪${grp(n)}`).replace(/(עלות ביקור )(\d+(?:\.\d+)?)/, (_, w, n) => `${w}₪${grp(n)}`);
export function eventLine(e) {
  if (e.source_reference === "opening") return "נפתחה העבודה";
  if (e.source_reference?.startsWith("visit_note:")) return `מה היה בביקור${e.visibility === "internal" ? " (פנימי)" : ""}: ${e.description}`;
  const t = EVENT[e.event_type] || "עדכון";
  return e.event_type === "approval" || e.event_type === "appointment" ? shekel(e.description) : `${t}: ${e.description}`;
}

const statusTag = (a) => a.status === "draft" ? "עוד לא אושר על ידי הלקוח (טיוטה)" : a.status === "pending" ? "נשלח ללקוח, ממתין לאישור" : a.status === "approved" ? "אושר על ידי הלקוח" : "";

function openingPart(w, ev, agreements, appts, open) {
  const said = ev.find((e) => e.source_reference === "opening");
  if (!said && !w.description) return null; // a job opened by the agent has a description and no opening words
  const a = agreements.find((x) => x.is_estimate) || agreements[0];
  const visit = [...appts].sort((x, y) => x.created_at < y.created_at ? -1 : 1)[0];
  const rows = [row("בעיה", w.title)];
  if (w.description && w.description !== said?.description) rows.push(row("פירוט", w.description));
  if (w.address) rows.push(row("כתובת", w.address));
  if (visit) rows.push(row(APPT_KIND[visit.kind] || "פגישה", bdi(`${fmtDT(visit.starts_at)} · ${APPT_STATUS[visit.status] || visit.status}`)));
  if (a && a.status !== "approved") { // once approved, the one bill below carries these lines
    for (const i of a.items || []) rows.push(row(`${KIND[i.kind] || i.kind}: ${i.description}`, i.amount === null ? "עוד לא ידוע" : money(i.amount)));
    if (a.add_vat) rows.push(row(`מע"מ ${rate(a.vat_rate)}%`, money(a.vat_amount)));
    if (a.overrun_cap) rows.push(row("חריגה מוסכמת עד", money(a.overrun_cap)));
    rows.push(row("סך הכול", money(a.total_amount), "total"));
  }
  return det("מה סוכם בפתיחה", [a && a.status !== "approved" && statusTag(a) ? el("p", { class: "tag" }, statusTag(a)) : null, el("ul", { class: "receipt" }, ...rows),
    said ? det("מה נאמר", [el("p", { class: "said" }, said.description)]) : null], open);
}

// ONE bill: the approved lines, the additions marked "ממתין לאישור" / "אושר", the VAT, one total (approved and pending stated)
function billPart(bill, sum, open) {
  return det("החשבון", [hasBill(bill) ? billList(bill) : el("p", { class: "mut" }, "עוד אין הסכם מאושר, ולכן אין חשבון.")], open);
}

const VSTATUS = { proposed: ["hold", "ממתין לאישור הלקוח"], confirmed: ["ok", "הלקוח אישר"], declined: ["act", "הלקוח דחה"], change_requested: ["act", "הלקוח ביקש מועד אחר"], cancelled: ["hold", "בוטל"] };

// The diagnosis visit and the work visit, each its own block with its own time, status and notes (only the ones that exist) -> { diag, work }
export function visitBlocks(w, appts, events, { cust = null, again = null } = {}) {
  const canMove = (a) => !!(cust && again) && a.status !== "cancelled" && Date.parse(a.starts_at) > Date.now() && !["completed", "closed"].includes(w.status);
  const pick = (kind) => { // the next live visit of this kind, else the last one held
    // a "no" that a newer visit answers is history (sent again at the same hour, the two tie and the old one could win)
    const answered = (a) => a.status === "declined" && appts.some((b) => b.kind === kind && b.status !== "cancelled" && b.status !== "declined" && Date.parse(b.created_at) > Date.parse(a.created_at));
    const live = appts.filter((a) => a.kind === kind && a.status !== "cancelled" && !answered(a)).sort((x, y) => Date.parse(x.starts_at) - Date.parse(y.starts_at));
    const noted = (a) => events.some((e) => e.source_reference === `visit_note:${a.id}`);
    return live.find((a) => Date.parse(a.starts_at) > Date.now()) || live.filter((a) => !noted(a)).at(-1) || live.at(-1) || null; // a visit held without a note comes first: its note is due
  };
  const diag = pick("diagnosis"), work = pick("work");
  const block = (kind, a) => {
    const notes = a ? events.filter((e) => e.source_reference === `visit_note:${a.id}`) : [];
    const [k, t] = VSTATUS[a.status] || ["hold", APPT_STATUS[a.status] || a.status];
    return el("div", { class: "card visit-block", role: "group", "aria-labelledby": `vb-${kind}` }, el("h2", { id: `vb-${kind}` }, VISIT_KIND[kind]),
      el("ul", { class: "receipt" }, row("תאריך ושעה", bdi(fmtDT(a.starts_at))), a.location || w.address ? row("כתובת", a.location || w.address) : null,
        row("מצב", stateTag(k, t)), a.requested_starts_at ? row("הלקוח ביקש", bdi(fmtDT(a.requested_starts_at))) : null,
        kind === "diagnosis" ? row("עלות הביקור", a.fee_total ? el("span", {}, money(a.fee_total), a.add_vat ? " כולל מע\"מ, בנפרד ממחיר העבודה" : ", בנפרד ממחיר העבודה") : "בלי תשלום") : null),
      el("p", {}, "משך: ", lasts(a.duration_minutes)),
      a.note ? el("p", {}, "הערות: ", a.note) : null,
      ...notes.map((e) => el("p", { class: "said" }, `הערה מהביקור${e.visibility === "internal" ? " (פנימית)" : ""}: ${e.description}`)),
      canMove(a) ? moveBtn(w, a, cust, again) : null, ["proposed", "confirmed", "change_requested"].includes(a.status) ? calendarBtn(a) : null);
  };
  return { diag: diag ? block("diagnosis", diag) : null, work: work ? block("work", work) : null, diagAppt: diag, workAppt: work };
}

// "הוספה ליומן": the standard .ics file (Google, Apple, Outlook) made by the server: UTC time, escaped text, no amounts and no links
function calendarBtn(a) {
  const b = el("button", { type: "button", class: "btn secondary noprint", id: `ics-${a.id}` }, "הוספה ליומן");
  b.addEventListener("click", async () => {
    try { await download(`/appointments/${a.id}/calendar.ics`, "appointment.ics", "text/calendar"); announce("✓ הקובץ הורד. פתחו אותו כדי להוסיף ליומן"); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
  });
  return b;
}

function moveBtn(w, a, cust, again) {
  const b = el("button", { type: "button", class: "btn secondary", id: `move-${a.id}` }, "שינוי מועד");
  b.addEventListener("click", () => rescheduleSheet({ w, appt: a, cust, address: w.address || cust.address, opener: b, saved: again }));
  return b;
}

// -> { parts: { opening, bill, diag, work, updates, summary, timeline } (nodes or null), bill, sum, events, agreements, appts }
// cust + again: the customer and a reload callback; with them each upcoming visit gets "שינוי מועד"
export async function jobParts(w, { open = false, cust = null, again = null } = {}) {
  const id = w.id, enc = (p) => api(`/work-orders/${id}${p}`);
  const [bill, sum, ev, ag, ap, up, ch, pm] = await Promise.all([enc("/bill"), enc("/summary"), enc("/events?limit=100"), enc("/agreements?limit=5"), enc("/appointments?limit=50"), enc("/updates?limit=50"), enc("/changes?limit=50"), enc("/permissions?limit=50")]);
  const vb = visitBlocks(w, ap.items, ev.items, { cust, again });
  const parts = { opening: openingPart(w, ev.items, ag.items, ap.items, open), bill: billPart(bill, sum, open), diag: vb.diag, work: vb.work, diagAppt: vb.diagAppt, workAppt: vb.workAppt };
  parts.updates = (up.items.length ? det("עדכונים ללקוח", [el("ul", { class: "list" }, ...up.items.map((u) => el("li", {}, el("div", { class: "item" }, el("span", { class: "name" }, `נשלח ${fmtDT(u.created_at)}`),
    el("span", { class: "sub" }, u.seen_at ? `נקרא ${fmtDT(u.seen_at)}` : "עוד לא נקרא"), u.question ? el("span", { class: "sub" }, "שאלת הלקוח: ", u.question) : null))))]) : null);
  parts.summary = bill.summary_text ? det("סיכום העבודה", [el("p", {}, bill.summary_text)], open) : null;
  parts.timeline = (det("מה קרה, לפי הסדר", [ev.items.length ? el("ol", { class: "timeline" }, ...ev.items.map((e) => el("li", {}, el("span", { class: "when" }, fmtDT(e.created_at)), el("p", {}, eventLine(e)))))
    : el("p", { class: "mut" }, "עוד לא קרה כלום.")]));
  return { parts, agreements: ag.items, changes: ch.items, permissions: pm.items, bill, sum, events: ev.items, appts: ap.items, sig: JSON.stringify([bill, sum, ev.items.length, ag.items, ap.items, up.items, ch.items, pm.items]) };
}

// disclosures are opened for printing (a closed one does not print), then restored
export function printOpen() {
  let was = [];
  addEventListener("beforeprint", () => { was = [...document.querySelectorAll("details")].filter((d) => !d.open); for (const d of was) d.open = true; });
  addEventListener("afterprint", () => { for (const d of was) d.open = false; });
}
