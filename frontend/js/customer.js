// customer.html?id=: the card (current job only), the history (only when asked: period presets, totals from the engine, print), or the last job.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, showErrors, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { det, jobParts } from "./jobview.js";
import { sendForApproval, visitSheet, waLinkNode } from "./visit.js";
import { boot, WO_STATUS, APPT_KIND, APPT_STATUS, UUID, bdi, dayStart, fmtD, fmtDT, guard, ilDate, money, q, row } from "./ui.js";

const params = new URLSearchParams(location.search);
const id = params.get("id") || "";
const content = $("#content");
const PENDING = { awaiting_customer: "ממתין לתשובת הלקוח", appointment_awaiting_answer: "פגישה ממתינה לתשובה", unseen_update: "עדכון שהלקוח עוד לא ראה" };



const here = (view, extra = {}) => `/pages/customer.html?${q({ id, ...(view ? { view } : {}), ...extra })}`;

async function card() {
  const s = await api(`/customers/${id}/summary`);
  $("#h1").textContent = s.customer.full_name;
  document.title = `${s.customer.full_name} – מה סיכמנו`;
  const w = s.current_work, nodes = [el("p", {}, el("a", { href: `tel:${s.customer.phone.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, s.customer.phone), " · ", s.customer.address)];
  if (w) {
    const a = w.next_appointment;
    const { parts } = await jobParts(await api(`/work-orders/${w.id}`), { cust: s.customer, again: () => guard(content, card) }); // the whole current job: nothing the owner needs is hidden, only closed
    nodes.push(el("div", { class: "card", role: "group", "aria-labelledby": "cur-h" }, el("h2", { id: "cur-h" }, "העבודה הנוכחית"),
      el("ul", { class: "receipt" }, row("עבודה", w.title), row("מצב", WO_STATUS[w.status] || w.status),
        a ? row("הפגישה הבאה", bdi(`${APPT_KIND[a.kind] || ""} ${fmtDT(a.starts_at)}`)) : row("הפגישה הבאה", "אין"),
        a ? row("מצב הפגישה", APPT_STATUS[a.status] || a.status) : null,
        row("סכום מוסכם", money(w.agreed_total))),
      w.pending.length ? el("p", { class: "tag" }, "ממתין: " + w.pending.map((p) => PENDING[p] || p).join(", ")) : null,
      a ? null : el("p", { class: "warn" }, "אין מועד לביקור")),
    visitButtons(s, w, a),
    ...parts,
    el("a", { class: "btn primary block", href: `/pages/job.html?${q({ id: w.id })}` }, "לתיק העבודה המלא"));
  } else nodes.push(stateBox("empty", "אין עבודה פעילה ללקוח הזה."));
  nodes.push(el("a", { class: "btn secondary block", href: here("history") }, s.previous_count ? `פעמים קודמות (${s.previous_count})` : "פעמים קודמות"));
  content.replaceChildren(...nodes);
}

// "קביעת ביקור" (a form) and, while the customer has not answered, "שליחה בוואטסאפ" (the portal link again)
function visitButtons(s, w, a) {
  const c = s.customer, set = el("button", { type: "button", class: "btn secondary block", id: "set-visit" }, "קביעת ביקור");
  set.addEventListener("click", () => visitSheet({ woId: w.id, phone: c.phone, name: c.full_name, address: c.address, opener: set, saved: () => guard(content, card) }));
  const out = el("div", { class: "form" }, set);
  if (a && a.status === "proposed") {
    const send = el("button", { type: "button", class: "btn secondary block", id: "send-wa" }, "שליחה ללקוח לאישור בוואטסאפ");
    send.addEventListener("click", async () => {
      send.setAttribute("aria-disabled", "true"); clearAnnounce();
      try { const link = await sendForApproval({ woId: w.id, phone: c.phone, name: c.full_name, appt: a, address: c.address }); out.append(waLinkNode(link)); announce("וואטסאפ נפתח עם הודעה ללקוח"); }
      catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { send.removeAttribute("aria-disabled"); }
    });
    out.append(send);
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
