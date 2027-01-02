// customer.html?id=: the card (header, the stage line, the screen of the CURRENT stage with one primary action, earlier stages closed under "שלבים קודמים"),
// the history (only when asked: period presets, totals from the engine, print), or the last job. The stage logic is in stageview.js; the job file shows the same screen.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, openSheet, put, showErrors, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { det, jobParts } from "./jobview.js";
import { flowOf, latestEstimate } from "./stage.js";
import { mountStage } from "./stageview.js";
import { sendInvite, waLinkNode, waUrl } from "./visit.js";
import { diagOn, loadProfile, wrapText } from "./wrap.js";
import { boot, UUID, WO_STATUS, bdi, dayStart, fmtD, fmtDT, guard, ilDate, liveRefresh, money, newWindow, q, redraw, row } from "./ui.js";

const params = new URLSearchParams(location.search);
const id = params.get("id") || "";
const content = $("#content");

const here = (view, extra = {}) => `/pages/customer.html?${q({ id, ...(view ? { view } : {}), ...extra })}`;

let lastSig = "";
// silent=true: a refresh while the page is open; it re-draws only when something the card shows has changed, and never over an estimate that is being edited
async function card(silent = false) {
  if (silent && content.querySelector("[data-editing]")) return;
  const s = await api(`/customers/${id}/summary`);
  const c = s.customer;
  $("#h1").textContent = c.full_name;
  document.title = `${c.full_name} – מה סיכמנו`;
  const prof = await loadProfile();
  const chat = waUrl(c.phone, wrapText("רציתי לעדכן אותך.", c.full_name, prof));
  const head = el("div", { class: "cust-head" }, el("p", { class: "mut" }, c.address), c.email ? el("p", { class: "mut" }, "אימייל: ", bdi(c.email)) : null,
    el("div", { class: "row" }, el("a", { class: "btn secondary", id: "call", href: `tel:${c.phone.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, c.phone),
      chat ? el("a", { class: "btn secondary", id: "chat", href: chat, target: "_blank", rel: "noopener" }, "וואטסאפ", newWindow()) : null));
  const prev = el("p", { class: "text-links" }, el("a", { id: "prev-link", href: here("history") }, s.previous_count ? `עבודות קודמות (${s.previous_count})` : "עבודות קודמות"));
  const mail = emailPart(c);
  const w = s.current_work;
  const app = await api(`/customers/${id}/app`).catch(() => null); // without an answer the block is left out, never the card
  if (!w) {
    const sg = JSON.stringify([s, app]);
    if (silent && sg === lastSig) return;
    const draw = () => put(content, head, stateBox("empty", "אין עבודה פעילה ללקוח הזה."), el("a", { class: "btn primary block", id: "open-job", href: `/pages/open.html?${q({ customer: c.id })}` }, "עבודה חדשה"), prev, mail, appPart({ ...c, id }, app, prof)); // no job yet: the first step is on home ("לקוח חדש") and the job is opened from there
    if (!silent) draw(); else if (!redraw(draw)) return false;
    lastSig = sg;
    return;
  }
  const full = await api(`/work-orders/${w.id}`);
  const again = () => guard(content, card);
  const cust = { phone: c.phone, full_name: c.full_name, address: c.address };
  const { parts, events, appts, bill, agreements, changes, permissions, sig } = await jobParts(full, { open: false, cust, again });
  const sg = JSON.stringify([s, full.status, sig, app]);
  if (silent && sg === lastSig) return;
  const draw = () => {
  const flow = flowOf({ status: full.status, appts, agreements, diag: diagOn() });
  const bottom = [...[mail, appPart({ ...c, id }, app, prof)].filter(Boolean), el("p", { class: "text-links" }, el("a", { id: "full-file", href: `/pages/job.html?${q({ id: w.id })}` }, "לתיק העבודה המלא"), el("a", { id: "prev-link", href: here("history") }, s.previous_count ? `עבודות קודמות (${s.previous_count})` : "עבודות קודמות"))];
  mountStage(content, { w: { ...full, pending: w.pending }, cust, flow, est: latestEstimate(agreements), appts, events, bill, agreements, changes, permissions, parts, again, top: [head], bottom, page: "card" });
  takeStep();
  };
  if (!silent) draw(); else if (!redraw(draw)) return false;
  lastSig = sg;
}

// "האפליקציה של הלקוח": joined or not, and the one thing to do about it. The invitation goes out in WhatsApp, pressed by the professional.
function appPart(c, app, prof) {
  if (!app) return null;
  const node = el("div", { class: "card cust-app noprint", role: "group", "aria-labelledby": "app-h" }, el("h2", { id: "app-h" }, "האפליקציה של הלקוח"));
  const offLink = (label) => {
    const off = el("button", { type: "button", class: "link", id: "app-off" }, label);
    off.addEventListener("click", () => disconnectSheet(c, off, !app.connected_since));
    return off;
  };
  if (app.connected_since) {
    node.append(el("p", { id: "app-state" }, "מחובר/ת מאז ", bdi(fmtD(app.connected_since)), app.phones > 1 ? ` · ${app.phones} טלפונים` : " · טלפון אחד"),
      ...(app.phones > 1 ? [el("p", { class: "mut", id: "app-many" }, "הטלפון האחרון הצטרף ב-", bdi(fmtD(app.last_joined)), '. "ניתוק" סוגר את כולם.')] : []),
      offLink("ניתוק מהאפליקציה"));
    return node;
  }
  node.append(el("p", { id: "app-state" }, "עוד לא הצטרף/ה"));
  const cancel = app.invite_open ? offLink("ביטול ההזמנה") : null;
  if (!app.can_invite) { if (cancel) node.append(cancel); return node; }
  const go = el("button", { type: "button", class: "btn secondary block", id: "app-invite" }, "שליחת הזמנה בוואטסאפ");
  let busy = false;
  go.addEventListener("click", async () => {
    if (busy) return;
    busy = true; clearAnnounce(); go.setAttribute("aria-disabled", "true");
    try { node.querySelector(".invite-link")?.remove(); node.append(el("div", { class: "invite-link" }, waLinkNode(await sendInvite(c, prof)))); announce("וואטסאפ נפתח עם ההזמנה"); }
    catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
    finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
  node.append(go, ...(cancel ? [cancel] : []));
  return node;
}

function disconnectSheet(c, opener, inviteOnly) {
  const yes = el("button", { type: "button", class: "btn", id: "app-off-yes" }, inviteOnly ? "כן, לבטל" : "כן, לנתק"), no = el("button", { type: "button", class: "btn" }, "לא, להשאיר");
  const what = inviteOnly ? `אי אפשר יהיה להצטרף מההזמנה ש${c.full_name} קיבל/ה. הקישורים בהודעות ממשיכים לעבוד.` : `האפליקציה של ${c.full_name} תפסיק להתעדכן, והעבודות יוסרו ממנה. הקישורים בהודעות ממשיכים לעבוד.`;
  const dlg = openSheet(inviteOnly ? "לבטל את ההזמנה?" : "לנתק מהאפליקציה?", el("div", { class: "form" }, el("p", {}, what),
    el("div", { class: "choice" }, yes, no)), opener);
  no.addEventListener("click", () => dlg.close());
  yes.addEventListener("click", async () => {
    yes.setAttribute("aria-disabled", "true");
    try { await api(`/customers/${id}/app`, { method: "DELETE" }); dlg.close(); await guard(content, card); announce(inviteOnly ? "✓ ההזמנה בוטלה" : "✓ הלקוח נותק מהאפליקציה"); }
    catch (e) { yes.removeAttribute("aria-disabled"); if (e.status !== 401) announce(e.message, { error: true }); }
  });
  no.focus();
}

// "?do=visit" (the next-step button of a card): press that step's button once. Nothing here sends anything by itself: the sheet or screen opens.
const STEP = { visit: "#new-time, #set-visit", estimate: "#next-estimate", fix: "#fix-send", start: "#start-work", finish: "#next-finish" };
function takeStep() {
  const key = params.get("do");
  if (!key) return;
  params.delete("do");
  window.history.replaceState(window.history.state, "", `?${params}`); // "history" alone is this page's own view
  content.querySelector(STEP[key] || null)?.click();
}

// the customer's e-mail (optional): where their appointments are sent, to add to their own calendar. A link to a sheet, so the card stays focused.
function emailPart(c) {
  if (!window.MS_CONFIG.customerEmail && !c.email) return null; // sending is off: nothing to offer; an address that exists can still be fixed or removed
  const opener = el("button", { type: "button", class: "link", id: "cust-mail-open" }, c.email ? "אימייל הלקוח" : "הוספת אימייל ללקוח");
  opener.addEventListener("click", () => emailSheet(c, opener));
  return el("p", { class: "text-links" }, opener);
}

function emailSheet(c, opener) {
  const input = el("input", { id: "cust-mail", name: "email", type: "email", dir: "ltr", maxlength: 254, autocomplete: "off", value: c.email || "", "aria-describedby": "cust-mail-hint cust-mail-err" });
  const save = el("button", { type: "submit", class: "btn secondary block", id: "cust-mail-save" }, "שמירת האימייל");
  const form = el("form", { class: "form", novalidate: true, method: "post" }, el("div", { class: "field" }, el("label", { for: input.id }, "אימייל הלקוח (לא חובה)"),
    el("span", { class: "hint", id: "cust-mail-hint" }, window.MS_CONFIG.customerEmail ? "לשליחת הביקורים ליומן ולתזכורות" : "שליחה באימייל ללקוחות עוד לא פעילה"), input, el("span", { class: "error", id: "cust-mail-err" })), save);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); clearAnnounce();
    const v = input.value.trim();
    if (v && !/^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/.test(v)) { showErrors([input], [{ input, message: "כתובת האימייל אינה תקינה. למשל: name@example.com" }]); return; }
    showErrors([input], []);
    try {
      await api(`/customers/${id}`, { method: "PATCH", body: { email: v || null } });
      c.email = v || null; opener.textContent = v ? "אימייל הלקוח" : "הוספת אימייל ללקוח";
      dlg.close(); announce(v ? "✓ האימייל נשמר" : "✓ האימייל נמחק");
    }
    catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
  });
  const dlg = openSheet("אימייל הלקוח", form, opener);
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
  const head = el("div", { class: "print-only" }, el("p", {}, `${c.full_name} · `, bdi(c.phone), ...(c.email ? [" · ", bdi(c.email)] : []), ` · ${c.address}`), el("p", {}, `תקופה: ${label()}`), el("p", {}, `הופק: ${fmtDT(new Date().toISOString())}`));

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
  else { voiceOn("customer"); guard(content, card); liveRefresh(card); }
}
