// What the professional does next in a job: a note on a visit that has passed, a price estimate, an addition, a new time for a visit, and the finish.
// Every amount comes from the server (the AI routes propose, the normal routes save); a sheet only edits what was proposed. Speech is optional: typing always works.
import { api } from "./api.js";
import { announce, clearAnnounce, el, openSheet, setError, showErrors } from "./dom.js";
import { micFor } from "./openform.js";
import { fmtDT, money } from "./ui.js";
import { sendForApproval, sendWa, visitFields, waLinkNode, waOption } from "./visit.js";
import { loadProfile, vatMode } from "./wrap.js";

const post = (path, body) => api(path, { method: "POST", body });
const MONEY_RE = /^[0-9]{1,10}(\.[0-9]{1,2})?$/;
const KINDS = [["part", "חלק"], ["labor", "עבודה"], ["other", "אחר"]];
const amt = (v) => (MONEY_RE.test(v) && Number(v) > 0 ? Number(v).toFixed(2) : null);

// a textarea with its own mic
function talkBox(id, label, value = "") {
  const i = el("textarea", { id, name: id, rows: 3, maxlength: 1500 }); i.value = value;
  return { i, node: el("div", { class: "field" }, el("label", { for: id }, label), i, micFor(i, label, "text"), el("span", { class: "error", id: id + "-err" })) };
}
// one press at a time; a failure is announced, the sheet stays
function press(btn, fn) {
  let busy = false;
  btn.addEventListener("click", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    busy = true; btn.setAttribute("aria-disabled", "true"); clearAnnounce();
    try { await fn(); } catch (e) { if (e.status !== 401) announce(e.message || "משהו השתבש. נסו שוב.", { error: true }); } finally { busy = false; btn.removeAttribute("aria-disabled"); }
  });
  return btn;
}
const needText = (t) => { if (t.i.value.trim()) return true; showErrors([t.i], [{ input: t.i, message: "יש לכתוב או להקליט משהו" }]); return false; };
// a proposal that did not come out: the question it asked
const unclear = (task) => { announce(task.result?.question || "לא הבנתי. אפשר לנסח שוב", { error: true }); };

// ---- a note on a visit that has passed ----
export function noteForm({ w, appt, kindName, saved }) {
  const t = talkBox(`n-${appt.id}`, "מה היה בביקור?");
  const show = el("input", { type: "checkbox", id: `nv-${appt.id}`, name: "show" });
  const go = el("button", { type: "button", class: "btn primary block", id: `n-save-${appt.id}` }, "שמירת ההערה");
  press(go, async () => {
    if (!needText(t)) return;
    const base = { description: t.i.value.trim(), source_type: "original", source_reference: `visit_note:${appt.id}` };
    // internal unless chosen: only a system event may be hidden from the customer
    await post(`/work-orders/${w.id}/events`, show.checked ? { ...base, event_type: "work_progress" } : { ...base, event_type: "system", visibility: "internal" });
    saved();
  });
  return el("div", { class: "card", role: "group", "aria-labelledby": `nh-${appt.id}` }, el("h2", { id: `nh-${appt.id}` }, `מה היה בביקור? ${kindName} ${fmtDT(appt.starts_at)}`), t.node,
    el("div", { class: "opt" }, show, el("label", { for: show.id }, "להציג ללקוח")), go);
}

// ---- estimate ----
export function estimateSheet({ w, cust, opener, saved }) {
  const t = talkBox("es-say", "מה מחיר העבודה? אפשר להקליט או להקליד");
  const calc = el("button", { type: "button", class: "btn primary block", id: "es-calc" }, "חישוב ההצעה");
  const out = el("div", {});
  const dlg = openSheet("הצעת מחיר", el("div", { class: "form" }, t.node, calc, out), opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(calc, async () => {
    if (!needText(t)) return;
    await loadProfile();
    const task = await post(`/work-orders/${w.id}/ai/estimate`, { text: t.i.value.trim() });
    const d = task.result?.data;
    if (task.status !== "completed" || !d) return unclear(task);
    card(d);
    announce("ההצעה מוכנה לבדיקה");
  });
  function card(d) {
    const rows = [], list = el("div", { class: "items-edit" });
    const add = (it = { kind: "part", description: "", amount: "" }) => {
      const k = rows.length + Math.random().toString(36).slice(2, 5);
      const kind = el("select", { id: `e${k}-kind` }, ...KINDS.map(([v, x]) => el("option", { value: v, ...(v === it.kind ? { selected: true } : {}) }, x)));
      const desc = el("input", { id: `e${k}-desc`, type: "text", maxlength: 200, autocomplete: "off", value: it.description || "" });
      const amount = el("input", { id: `e${k}-amt`, type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: it.amount || "" });
      const rm = el("button", { type: "button", class: "btn secondary" }, "הסרת פריט");
      const f = (i, l) => el("div", { class: "field" }, el("label", { for: i.id }, l), i, el("span", { class: "error", id: i.id + "-err" }));
      const box = el("fieldset", { class: "choices item-edit" }, el("legend", {}, "פריט"), f(kind, "סוג"), f(desc, "תיאור"), f(amount, "סכום ב-₪ לפני מע\"מ (ריק = עוד לא ידוע)"), rm);
      const r = { kind, desc, amount, box }; rows.push(r); list.append(box);
      rm.addEventListener("click", () => { rows.splice(rows.indexOf(r), 1); box.remove(); addBtn.focus(); });
    };
    const addBtn = el("button", { type: "button", class: "btn secondary" }, "הוספת פריט");
    addBtn.addEventListener("click", () => { add(); rows[rows.length - 1].desc.focus(); });
    for (const it of d.items) add(it);
    const said = d.add_vat_source === "original";
    const vat = el("input", { type: "checkbox", id: "es-vat", name: "vat", ...((said ? d.add_vat : vatMode() !== "exempt") ? { checked: true } : {}) });
    const cap = el("input", { id: "es-cap", type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: d.overrun_cap || "" });
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "es-wa" });
    const go = el("button", { type: "button", class: "btn primary block", id: "es-save" }, "שמירה ושליחה ללקוח");
    out.replaceChildren(el("h3", {}, "פריטים ומחירים"), list, addBtn,
      el("div", { class: "opt" }, vat, el("label", { for: "es-vat" }, "להוסיף מע\"מ")),
      el("div", { class: "field" }, el("label", { for: "es-cap" }, "חריגה מוסכמת עד ₪ (ריק = בלי)"), cap, el("span", { class: "error", id: "es-cap-err" })), wa.node, go);
    press(go, async () => {
      const errs = [], items = [];
      for (const r of rows) {
        setError(r.desc, ""); setError(r.amount, "");
        const dsc = r.desc.value.trim(), a = r.amount.value.trim().replace(",", ".");
        if (!dsc && !a) continue;
        if (!dsc) errs.push({ input: r.desc, message: "יש להזין תיאור לפריט" });
        else if (a && !amt(a)) errs.push({ input: r.amount, message: "יש להזין סכום תקין, למשל 120 או 120.50" });
        else items.push({ kind: r.kind.value, description: dsc, amount: a ? amt(a) : null });
      }
      const c = cap.value.trim().replace(",", ".");
      setError(cap, "");
      if (c && !amt(c)) errs.push({ input: cap, message: "יש להזין סכום תקין, או להשאיר ריק" });
      if (!items.length && !errs.length) errs.push({ input: rows[0]?.desc || addBtn, message: "יש להוסיף לפחות פריט אחד" });
      if (errs.length) { showErrors([cap, ...rows.flatMap((r) => [r.desc, r.amount])], errs); return; }
      const ag = await post(`/work-orders/${w.id}/agreements`, { items, add_vat: vat.checked, is_estimate: true, ...(c ? { overrun_cap: amt(c) } : {}), terms: "הצעת מחיר" });
      await post(`/agreements/${ag.id}/submit`, { version: ag.version });
      did = true;
      let link = null, failed = null;
      if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: (url) => `שלחנו לך הצעת מחיר. לאישור, לשאלה או לדחייה: ${url}` }); } catch (e) { failed = e.message; } }
      out.replaceChildren(el("p", { class: "tag" }, "✓ ההצעה נשמרה והוגשה ללקוח לאישור"),
        el("p", {}, link ? "וואטסאפ נפתח עם הודעה ללקוח." : failed ? `הקישור ללקוח לא נוצר: ${failed}` : "הלקוח עוד לא קיבל הודעה."), link ? waLinkNode(link) : null);
      announce("✓ ההצעה נשמרה");
    });
  }
  return dlg;
}

// ---- an addition ----
export function changeSheet({ w, cust, opener, saved }) {
  const t = talkBox("ch-say", "מה התוספת ומה מחירה? אפשר להקליט או להקליד");
  const calc = el("button", { type: "button", class: "btn primary block", id: "ch-calc" }, "חישוב התוספת");
  const out = el("div", {});
  const dlg = openSheet("תוספת לעבודה", el("div", { class: "form" }, t.node, calc, out), opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(calc, async () => {
    if (!needText(t)) return;
    const task = await post(`/work-orders/${w.id}/ai/change`, { text: t.i.value.trim() });
    const d = task.result?.data;
    if (task.status !== "completed" || !d) return unclear(task);
    const within = d.suggestion === "within_overrun" && !!d.permission_id;
    const desc = el("input", { id: "ch-desc", type: "text", maxlength: 300, autocomplete: "off", value: d.description });
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "ch-wa" });
    const go = el("button", { type: "button", class: "btn primary block", id: "ch-save" }, within ? "הוספת התוספת" : "שליחה ללקוח לאישור");
    out.replaceChildren(el("div", { class: "field" }, el("label", { for: "ch-desc" }, "תיאור התוספת"), desc, el("span", { class: "error", id: "ch-desc-err" })),
      el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "סך התוספת כולל מע\"מ"), money(d.gross_total))),
      el("p", { class: within ? "tag" : "warn", id: "ch-where" }, within ? `בתוך החריגה המוסכמת. התוספת תתווסף ותוצג ללקוח כעדכון. נשארו ₪${d.overrun_remaining}.`
        : "מעל החריגה המוסכמת. התוספת תישלח ללקוח לאישור."), wa.node, go);
    announce("התוספת מוכנה לבדיקה");
    press(go, async () => {
      const description = desc.value.trim();
      if (!description) { showErrors([desc], [{ input: desc, message: "יש להזין תיאור" }]); return; }
      const money2 = d.items?.length ? { items: d.items.map(({ kind, description: x, amount }) => ({ kind, description: x, amount })) } : { net_amount: d.net_amount };
      const ch = await post(`/work-orders/${w.id}/changes`, { description, ...money2, add_vat: d.add_vat });
      did = true;
      if (within) {
        await post(`/changes/${ch.id}/apply-permission`, { permission_id: d.permission_id, version: ch.version, scope_confirmed: true });
        let link = null, failed = null;
        if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: (url) => `עדכנו תוספת לעבודה בתוך החריגה המוסכמת (₪${d.gross_total}). אפשר לראות בקישור: ${url}` }); } catch (e) { failed = e.message; } }
        out.replaceChildren(el("p", { class: "tag" }, "✓ התוספת נוספה. הלקוח יראה אותה כעדכון בתוך החריגה."),
          failed ? el("p", { class: "error" }, `הקישור ללקוח לא נוצר: ${failed}`) : null, link ? waLinkNode(link) : null);
        announce("✓ התוספת נוספה"); return;
      }
      await post(`/changes/${ch.id}/submit`, { version: ch.version });
      let link = null, failed = null;
      if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: (url) => `יש תוספת לעבודה (₪${d.gross_total}) שממתינה לאישור שלך: ${url}` }); } catch (e) { failed = e.message; } }
      out.replaceChildren(el("p", { class: "tag" }, `✓ התוספת נשלחה. ממתין לתשובה של ${cust.full_name}`),
        failed ? el("p", { class: "error" }, `הקישור ללקוח לא נוצר: ${failed}`) : null, link ? waLinkNode(link) : null);
      announce("✓ התוספת נשלחה ללקוח");
    });
  });
  return dlg;
}

// ---- a new time for a visit ----
export function rescheduleSheet({ w, appt, cust, address, opener, saved }) {
  const f = visitFields({ kind: appt.kind, iso: appt.starts_at, none: false, id: "rs" });
  const wa = waOption({ phone: cust.phone, hasVisit: true, id: "rs-wa" });
  const go = el("button", { type: "button", class: "btn primary block", id: "rs-save" }, "שינוי המועד");
  const form = el("div", { class: "form" }, f.node, wa.node, go);
  const dlg = openSheet("שינוי מועד", form, opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(go, async () => {
    const v = f.read();
    if (!v) return;
    if (!v.kind) { showErrors([document.getElementById("rs-date")], [{ input: document.getElementById("rs-date"), message: "יש להזין תאריך ושעה" }]); return; }
    const moved = await post(`/appointments/${appt.id}/reschedule`, { version: appt.version, starts_at: v.starts_at });
    did = true;
    let link = null, failed = null;
    if (wa.on) { try { link = await sendForApproval({ woId: w.id, phone: cust.phone, name: cust.full_name, appt: moved, address, changed: true }); } catch (e) { failed = e.message; } }
    form.replaceChildren(el("p", { class: "tag" }, `✓ המועד שונה ל-${fmtDT(moved.starts_at)}`),
      el("p", {}, link ? "וואטסאפ נפתח עם המועד החדש לאישור הלקוח." : failed ? `הקישור ללקוח לא נוצר: ${failed}` : "הלקוח עוד לא קיבל הודעה."), link ? waLinkNode(link) : null);
    announce("✓ המועד שונה");
  });
  return dlg;
}

// ---- finish: a short summary, the job done, the bill ----
export function finishSheet({ w, cust, opener, saved }) {
  const t = talkBox("fi-say", "מה עשיתם? משפט או שניים");
  const calc = el("button", { type: "button", class: "btn primary block", id: "fi-calc" }, "ניסוח הסיכום");
  const out = el("div", {});
  const dlg = openSheet("סיום העבודה", el("div", { class: "form" }, t.node, calc, out), opener);
  let did = false, completed = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(calc, async () => {
    if (!needText(t)) return;
    const task = await post(`/work-orders/${w.id}/ai/completion`, { text: t.i.value.trim() });
    const d = task.result?.data;
    if (task.status !== "completed" || !d) return unclear(task);
    const sum = talkBox("fi-sum", "סיכום העבודה (הלקוח יראה אותו)", d.text);
    const go = el("button", { type: "button", class: "btn primary block", id: "fi-save" }, "סיום העבודה");
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "fi-wa" });
    out.replaceChildren(sum.node, el("p", { class: "mut" }, "הסיכום והחשבון יוצגו ללקוח בפורטל."), wa.node, go);
    announce("הסיכום מוכן לבדיקה");
    press(go, async () => {
      const text = sum.i.value.trim();
      if (!text) { showErrors([sum.i], [{ input: sum.i, message: "יש להזין סיכום" }]); return; }
      if (!completed) {
        try { await post(`/work-orders/${w.id}/complete`); } catch (e) { // the client turns every 409 into one generic line: say the real reason
          if (e.code === "pending_requests") { announce("יש בקשות הממתינות להחלטת הלקוח. המתינו לתשובה לפני סיום.", { error: true }); return; }
          throw e;
        }
        completed = true; did = true;
      }
      await post(`/work-orders/${w.id}/completion-summary`, { text });
      const bill = await api(`/work-orders/${w.id}/bill`);
      let link = null, failed = null;
      if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: (url) => `העבודה הסתיימה. הסיכום והחשבון, ואפשר גם לכתוב לנו איך היה השירות: ${url}` }); } catch (e) { failed = e.message; } }
      out.replaceChildren(el("p", { class: "tag" }, "✓ העבודה הושלמה"), el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "החשבון, סך הכול"), money(bill.total))),
        failed ? el("p", { class: "error" }, `הקישור ללקוח לא נוצר: ${failed}. אפשר לשלוח את הסיכום שוב מכרטיס הלקוח.`) : null, link ? waLinkNode(link) : null);
      announce("✓ העבודה הושלמה");
    });
  });
  return dlg;
}

// ---- start the work: the status becomes "בביצוע", the customer may be told ----
export function startSheet({ w, cust, opener, saved }) {
  const wa = waOption({ phone: cust.phone, hasVisit: true, id: "st-wa" });
  const go = el("button", { type: "button", class: "btn primary block", id: "st-go" }, "התחלת העבודה");
  const form = el("div", { class: "form" }, el("p", {}, "העבודה תסומן כ\"בביצוע\"."), wa.node, go);
  const dlg = openSheet("התחלת העבודה", form, opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(go, async () => {
    await api(`/work-orders/${w.id}`, { method: "PATCH", body: { status: "in_progress" } });
    did = true;
    let link = null, failed = null;
    if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: (url) => `התחלנו בעבודה. אפשר לעקוב בקישור: ${url}` }); } catch (e) { failed = e.message; } }
    form.replaceChildren(el("p", { class: "tag" }, "✓ העבודה בביצוע"),
      el("p", {}, link ? "וואטסאפ נפתח עם הודעה ללקוח." : failed ? `הקישור ללקוח לא נוצר: ${failed}` : "הלקוח עוד לא קיבל הודעה."), link ? waLinkNode(link) : null);
    announce("✓ העבודה בביצוע");
  });
  return dlg;
}

// ---- send the same thing again (a pending estimate, the completion summary): a button that opens WhatsApp with a fresh portal link ----
export function resendButton({ id, text, w, cust, body }) {
  const b = el("button", { type: "button", class: "btn secondary block", id }, text), out = el("div", { class: "form" }, b);
  press(b, async () => {
    const link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body });
    out.append(waLinkNode(link));
    announce("וואטסאפ נפתח עם הודעה ללקוח");
  });
  return out;
}
export const ESTIMATE_MSG = (url) => `שלחנו לך הצעת מחיר. לאישור, לשאלה או לדחייה: ${url}`;
export const SUMMARY_MSG = (url) => `העבודה הסתיימה. הסיכום והחשבון, ואפשר גם לכתוב לנו איך היה השירות: ${url}`;
