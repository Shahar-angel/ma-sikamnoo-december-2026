// customer.html?id=: the card (focused: header, stage line, "where we are", the next step, a link to the whole file), the history (only when asked: period presets, totals from the engine, print), or the last job.
// Everything else about the job (details, timeline, bill) lives in the job file; nothing was removed, only moved off the card.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, showErrors, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { det } from "./jobview.js";
import { ESTIMATE_MSG, SUMMARY_MSG, changeSheet, estimateSheet, finishSheet, resendButton, rescheduleSheet, startSheet } from "./jobactions.js";
import { STAGES, stageOf } from "./stage.js";
import { sendForApproval, visitSheet, waLinkNode, waUrl } from "./visit.js";
import { loadProfile, wrapText } from "./wrap.js";
import { boot, APPT_KIND, APPT_STATUS, UUID, WO_STATUS, bdi, dayStart, fmtD, fmtDT, guard, ilDate, money, q, row, stateTag } from "./ui.js";

const params = new URLSearchParams(location.search);
const id = params.get("id") || "";
const content = $("#content");
const AGREEMENT = { draft: ["act", "טיוטה, עוד לא נשלחה ללקוח"], pending: ["hold", "ממתינה לתשובת הלקוח"], approved: ["ok", "הלקוח אישר"], rejected: ["act", "הלקוח דחה"] };
const VISIT = { proposed: ["hold", "ממתינה לאישור הלקוח"], confirmed: ["ok", "הלקוח אישר"], declined: ["act", "הלקוח דחה"], change_requested: ["act", "הלקוח ביקש מועד אחר"] };

const here = (view, extra = {}) => `/pages/customer.html?${q({ id, ...(view ? { view } : {}), ...extra })}`;

// the stage line: an ordered list (a thin line behind four circles); the current step says so in text and aria-current, done ones have a check mark
function stageLine(cur) {
  return el("ol", { class: "stages", "aria-label": "שלבי העבודה" }, ...STAGES.map((name, i) => el("li", { class: i < cur ? "done" : "", ...(i === cur ? { "aria-current": "step" } : {}) },
    el("span", { class: "dot", "aria-hidden": "true" }, i < cur ? "✓" : String(i + 1)), name,
    el("span", { class: "sr" }, i < cur ? " (הושלם)" : i === cur ? " (השלב הנוכחי)" : " (עוד לא)"))));
}

// the visit worth showing: the next live one, else the last one that was held
function pickVisit(appts) {
  const live = appts.filter((a) => a.status !== "cancelled").sort((x, y) => Date.parse(x.starts_at) - Date.parse(y.starts_at));
  return live.find((a) => Date.parse(a.starts_at) > Date.now()) || live.at(-1) || null;
}
const pickEstimate = (ags) => ags.find((a) => a.status === "approved") || [...ags].filter((a) => a.status !== "superseded" && a.status !== "cancelled").sort((x, y) => Date.parse(y.created_at) - Date.parse(x.created_at))[0] || null;

async function card() {
  const s = await api(`/customers/${id}/summary`);
  const c = s.customer;
  $("#h1").textContent = c.full_name;
  document.title = `${c.full_name} – מה סיכמנו`;
  const prof = await loadProfile();
  const chat = waUrl(c.phone, wrapText("רציתי לעדכן אותך.", c.full_name, prof));
  const head = el("div", { class: "cust-head" }, el("p", { class: "mut" }, c.address),
    el("div", { class: "row" }, el("a", { class: "btn secondary", id: "call", href: `tel:${c.phone.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, c.phone),
      chat ? el("a", { class: "btn secondary", id: "chat", href: chat, target: "_blank", rel: "noopener" }, "וואטסאפ") : null));
  const nodes = [head], w = s.current_work;
  if (!w) {
    nodes.push(stateBox("empty", "אין עבודה פעילה ללקוח הזה."));
    // no job yet: the first step is on home ("לקוח חדש") and the job is opened from there
  } else {
    const [full, ag, ap, ev] = await Promise.all([api(`/work-orders/${w.id}`), api(`/work-orders/${w.id}/agreements?limit=5`), api(`/work-orders/${w.id}/appointments?limit=50`), api(`/work-orders/${w.id}/events?limit=100`)]);
    const stage = stageOf({ status: w.status, appts: ap.items, agreements: ag.items });
    const again = () => guard(content, card);
    const est = pickEstimate(ag.items), visit = pickVisit(ap.items);
    const upcoming = ap.items.filter((a) => a.status !== "cancelled" && Date.parse(a.starts_at) > Date.now());
    const feedback = ev.items.find((e) => e.source_reference === "feedback");
    const rows = [];
    if (est) { const [k, t] = AGREEMENT[est.status] || ["hold", est.status]; rows.push(el("li", { class: "rrow wrap" }, el("span", {}, est.status === "approved" ? "סכום מוסכם" : "הצעת מחיר"), el("span", {}, money(est.status === "approved" ? w.agreed_total : est.total_amount), " ", stateTag(k, t)))); }
    if (visit) { const [k, t] = VISIT[visit.status] || ["hold", APPT_STATUS[visit.status] || visit.status]; rows.push(el("li", { class: "rrow wrap" }, el("span", {}, APPT_KIND[visit.kind] || "ביקור"), el("span", {}, bdi(fmtDT(visit.starts_at)), " ", stateTag(k, t)))); }
    const where = el("div", { class: "card", role: "group", "aria-labelledby": "now-h" }, el("h2", { id: "now-h" }, "איפה אנחנו עכשיו"), el("p", { class: "mut" }, w.title),
      rows.length ? el("ul", { class: "receipt" }, ...rows) : el("p", {}, stage === 3 ? "העבודה הסתיימה." : "עוד אין ביקור או הצעת מחיר."),
      stage < 3 && !upcoming.length ? el("p", { class: "warn" }, "אין מועד לביקור") : null,
      w.pending.includes("unseen_update") ? el("p", {}, stateTag("hold", "עדכון שהלקוח עוד לא ראה")) : null);
    nodes.push(el("section", { "aria-label": "התקדמות" }, stageLine(stage)), where);
    if (stage === 3 && feedback) nodes.push(el("div", { class: "card", role: "group", "aria-labelledby": "fb-h" }, el("h2", { id: "fb-h" }, "משוב הלקוח"), stateTag("ok", "הלקוח כתב"), el("p", { class: "said" }, feedback.description.replace(/^משוב הלקוח: /, ""))));
    else if (stage === 3) nodes.push(el("p", { class: "mut" }, "הלקוח עוד לא כתב משוב."));
    nodes.push(nextStep({ s, w: full, stage, est, visit, upcoming, again }),
      el("a", { class: "btn primary block", id: "full-file", href: `/pages/job.html?${q({ id: w.id })}` }, "לתיק העבודה המלא"));
  }
  nodes.push(el("a", { class: "btn secondary block", href: here("history") }, s.previous_count ? `פעמים קודמות (${s.previous_count})` : "פעמים קודמות"));
  content.replaceChildren(...nodes);
}

// the next step of the stage: existing sheets, "שינוי" for the visit, and the WhatsApp message again where the customer has not got it
function nextStep({ s, w, stage, est, visit, upcoming, again }) {
  const c = s.customer, cust = { phone: c.phone, full_name: c.full_name, address: c.address };
  const btn = (bid, text, sheet, cls = "secondary") => { const b = el("button", { type: "button", class: `btn ${cls} block`, id: bid }, text); b.addEventListener("click", () => sheet({ w, cust, opener: b, saved: again })); return b; };
  const out = el("div", { class: "form", role: "group", "aria-label": "מה הלאה" });
  const setVisit = () => { const b = el("button", { type: "button", class: "btn secondary block", id: "set-visit" }, "קביעת ביקור");
    b.addEventListener("click", () => visitSheet({ woId: w.id, phone: c.phone, name: c.full_name, address: c.address, opener: b, saved: again })); return b; };
  const move = (a) => { const b = el("button", { type: "button", class: "btn secondary block", id: `move-${a.id}` }, "שינוי מועד");
    b.addEventListener("click", () => rescheduleSheet({ w, appt: a, cust, address: w.address || c.address, opener: b, saved: again })); return b; };
  if (stage === 3) {
    out.append(resendButton({ id: "resend-summary", text: "שליחת הסיכום ללקוח בוואטסאפ", w, cust, body: SUMMARY_MSG }));
    return out;
  }
  const noEstimate = !est || est.status === "draft" || est.status === "rejected";
  if (stage <= 1) {
    out.append(setVisit());
    if (noEstimate) out.append(btn("next-estimate", "הצעת מחיר", estimateSheet));
    else if (est.status === "pending") out.append(resendButton({ id: "resend-estimate", text: "שליחה חוזרת של ההצעה", w, cust, body: ESTIMATE_MSG }));
  } else {
    if (w.status !== "in_progress") out.append(btn("start-work", "התחלת העבודה", startSheet, "primary"));
    out.append(btn("next-change", "תוספת", changeSheet), btn("next-finish", "סיום", finishSheet), setVisit());
  }
  if (visit && upcoming.includes(visit)) out.append(move(visit));
  const proposed = upcoming.find((a) => a.status === "proposed"); // any visit the customer has not answered yet can be sent again
  if (proposed) {
    const send = el("button", { type: "button", class: "btn secondary block", id: "send-wa" }, "שליחה ללקוח לאישור בוואטסאפ"), box = el("div", { class: "form" }, send);
    send.addEventListener("click", async () => {
      send.setAttribute("aria-disabled", "true");
      try { const link = await sendForApproval({ woId: w.id, phone: c.phone, name: c.full_name, appt: proposed, address: c.address }); box.append(waLinkNode(link)); announce("וואטסאפ נפתח עם הודעה ללקוח"); }
      catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { send.removeAttribute("aria-disabled"); }
    });
    out.append(box);
  }
  return out;
}

async function lastJob() { // "מה עשיתי אצל משה בפעם הקודמת?": the newest job of the history, as a job file
  const h = await api(`/customers/${id}/history?limit=1`);
  if (!h.items.length) { $("#h1").textContent = h.customer.full_name; content.replaceChildren(stateBox("empty", "אין עבודות ללקוח הזה עדיין."), el("a", { class: "btn secondary block", href: here() }, "לכרטיס הלקוח")); return; }
  location.replace(`/pages/job.html?${q({ id: h.items[0].work_order_id })}`);
}

// ---- history ----
const PERIODS = { year: "השנה", month: "החודש", last_year: "שנה שעברה", all: "הכול", range: "טווח" };
function presetRange(key) {
  const t = ilDate();
  if (key === "year") return { from: dayStart(t.y, 1, 1), to: dayStart(t.y + 1, 1, 1) };
  if (key === "month") return { from: dayStart(t.y, t.m, 1), to: dayStart(t.y, t.m + 1, 1) };
  if (key === "last_year") return { from: dayStart(t.y - 1, 1, 1), to: dayStart(t.y, 1, 1) };
  return {};
}
const lastDay = (iso) => fmtD(new Date(Date.parse(iso) - 60000)); // "to" is exclusive: the last day shown is the one before it

const urlRange = () => { const f = params.get("from"), t = params.get("to"); return f && t && !isNaN(Date.parse(f)) && !isNaN(Date.parse(t)) ? { from: f, to: t } : {}; }; // a hand-edited address cannot break the page

async function history(state = { key: urlRange().from ? "range" : "all", ...urlRange() }) {
  const PAGE = 20;
  let offset = 0, c = null;
  const label = () => state.from ? `${fmtD(state.from)} – ${lastDay(state.to)}` : "כל התקופות";
  const range = { from: state.from, to: state.to };
  const get = (o) => api(`/customers/${id}/history?${q({ ...(range.from ? range : {}), limit: PAGE, offset: o })}`);
  const first = await get(0);
  c = first.customer;
  $("#h1").textContent = `פעמים קודמות אצל ${c.full_name}`;
  document.title = `היסטוריית ${c.full_name} – ${label()} – מה סיכמנו`;

  const chips = el("div", { class: "chips", role: "group", "aria-label": "תקופה" }, ...Object.entries(PERIODS).map(([k, t]) =>
    el("button", { type: "button", class: "chip", "data-k": k, "aria-pressed": String(k === state.key) }, t)));
  const dateInput = (name, text, v) => el("div", { class: "field" }, el("label", { for: name }, text), el("input", { id: name, name, type: "date", value: v || "", "aria-describedby": `${name}-err` }), el("span", { class: "error", id: `${name}-err` }));
  const sel = (iso) => { const t = ilDate(new Date(iso)); return `${t.y}-${String(t.m).padStart(2, "0")}-${String(t.d).padStart(2, "0")}`; };
  const rangeForm = el("form", { class: "form", novalidate: true, method: "post", hidden: state.key !== "range" },
    dateInput("rf", "מתאריך", state.from && sel(state.from)), dateInput("rt", "עד תאריך (כולל)", state.to && sel(new Date(Date.parse(state.to) - 60000))), el("button", { type: "submit", class: "btn secondary block" }, "הצגה"));
  const totals = el("div", { class: "card", role: "group", "aria-labelledby": "tot-h" });
  const list = el("ul", { class: "list", "aria-label": "העבודות" });
  const more = el("button", { type: "button", class: "btn secondary block" }, "הצגת עוד");
  const empty = el("div", {});
  const printBtn = el("button", { type: "button", class: "btn secondary block noprint" }, "להדפסה / PDF");
  const head = el("div", { class: "print-only" }, el("p", {}, `${c.full_name} · `, bdi(c.phone), ` · ${c.address}`), el("p", {}, `תקופה: ${label()}`), el("p", {}, `הופק: ${fmtDT(new Date().toISOString())}`));

  function fill(out, append) {
    const t = out.totals;
    if (!append) {
      totals.replaceChildren(el("h2", { id: "tot-h" }, `סה"כ לתקופה: ${label()}`), el("ul", { class: "receipt" },
        row("עבודות", String(t.jobs)), row("סכום מוסכם", el("span", { class: "big" }, money(t.agreed_total_sum))), row("ביקורי אבחון (בנפרד)", money(t.visit_fees_sum))));
      list.replaceChildren(); empty.replaceChildren();
    }
    list.append(...out.items.map((j) => el("li", {}, el("a", { class: "item", href: `/pages/job.html?${q({ id: j.work_order_id })}` },
      el("span", { class: "name" }, `${fmtD(j.completed_at || j.opened_at || new Date().toISOString())} · ${j.title}`),
      el("span", { class: "sub" }, "סכום סופי: ", money(j.agreed_total), ` · ${WO_STATUS[j.status] || j.status}`),
      j.visit_fee ? el("span", { class: "sub" }, "ביקור אבחון, בנפרד: ", money(j.visit_fee)) : null,
      j.changes_count ? el("span", { class: "sub" }, `תוספות שאושרו: ${j.changes_count}`) : null,
      j.summary_text ? el("span", { class: "sub" }, j.summary_text) : null))));
    offset += out.items.length;
    more.hidden = offset >= t.jobs;
    if (!t.jobs) empty.replaceChildren(stateBox("empty", range.from ? "אין עבודות בתקופה הזו." : "עוד אין פעמים קודמות."));
  }
  fill(first, false);
  document.title = `היסטוריית ${c.full_name} – ${label()} – מה סיכמנו`;

  async function reload(next) {
    state = next; clearAnnounce();
    document.title = `היסטוריית ${c.full_name} – ${label()} – מה סיכמנו`;
    range.from = state.from; range.to = state.to; offset = 0;
    try { fill(await get(0), false); announce(`סה"כ לתקופה ${label()}: ${totals.querySelector(".rrow").lastChild.textContent} עבודות`); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
  }
  for (const b of chips.children) b.addEventListener("click", () => {
    const k = b.dataset.k;
    for (const o of chips.children) o.setAttribute("aria-pressed", String(o === b));
    rangeForm.hidden = k !== "range";
    if (k === "range") { $("#rf").focus(); return; }
    reload({ key: k, ...presetRange(k) });
  });
  rangeForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const f = $("#rf"), t = $("#rt"), errs = [];
    if (!f.value) errs.push({ input: f, message: "יש לבחור תאריך התחלה" });
    if (!t.value) errs.push({ input: t, message: "יש לבחור תאריך סיום" });
    if (!errs.length && f.value > t.value) errs.push({ input: t, message: "תאריך הסיום חייב להיות אחרי תאריך ההתחלה" });
    showErrors([f, t], errs);
    if (errs.length) return;
    const [a, b] = [f.value, t.value].map((v) => v.split("-").map(Number));
    reload({ key: "range", from: dayStart(a[0], a[1], a[2]), to: dayStart(b[0], b[1], b[2] + 1) });
  });
  more.addEventListener("click", async () => {
    const before = list.children.length;
    try { fill(await get(offset), true); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); return; }
    list.children[before]?.querySelector("a").focus();
  });
  printBtn.addEventListener("click", () => window.print());
  content.replaceChildren(head, el("a", { class: "link noprint", href: here() }, "חזרה לכרטיס"), list, empty, more,
    det("סכומים לפי תקופה", [chips, rangeForm, totals, printBtn], state.key === "range")); // closed unless a period came with the address (voice: "כמה גביתי מדנה השנה?")
}

// started last: every const above is initialised before the first screen runs
if (boot("customer")) {
  if (!UUID.test(id)) content.replaceChildren(stateBox("error", "הלקוח לא נמצא. חזרו לחיפוש.")); // nothing is requested with a malformed id
  else if (params.get("view") === "history") guard(content, () => history()); // no voice here: the history is read, not talked to
  else if (params.get("view") === "last_job") guard(content, lastJob);
  else { voiceOn("customer"); guard(content, card); }
}
