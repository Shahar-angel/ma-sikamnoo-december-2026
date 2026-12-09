// What the professional does next in a job: a note on a visit that has passed, a price estimate, an addition, a new time for a visit, and the finish.
// Every amount comes from the server (the AI routes propose, the normal routes save); a sheet only edits what was proposed. Speech is optional: typing always works.
import { api } from "./api.js";
import { announce, clearAnnounce, el, openSheet, setError, showErrors } from "./dom.js";
import { micFor } from "./openform.js";
import { fmtDT, money } from "./ui.js";
import { itemsEditor, amt } from "./itemsedit.js";
import { msgAddition, msgCompletion, msgEstimate, msgReschedule, msgStarted } from "./messages.js";
import { sendWa, visitFields, waLinkNode, waOption } from "./visit.js";
import { loadProfile, vatMode } from "./wrap.js";

const post = (path, body) => api(path, { method: "POST", body });
const billOf = (w) => api(`/work-orders/${w.id}/bill`);

// a textarea with its own mic
function talkBox(id, label, value = "") {
  const i = el("textarea", { id, name: id, rows: 3, maxlength: 1500 }); i.value = value;
  return { i, node: el("div", { class: "field" }, el("label", { for: id }, label), i, micFor(i, label, "text"), el("span", { class: "error", id: id + "-err" })) };
}
// A correction by words: "הברז 250 לא 200", "תוסיף עוד אטם 30". The rows on the sheet go to the agent with the sentence; it returns the rows after the correction.
// Nothing is saved or sent from here: the owner still reads the rows and confirms.
function correctionBox(id, ed, path, redraw) {
  const t = talkBox(id, "תיקון במילים (אפשר להקליד או להקליט)");
  const go = el("button", { type: "button", class: "btn secondary block", id: id + "-go" }, "תיקון השורות");
  press(go, async () => {
    if (!t.i.value.trim()) { showErrors([t.i], [{ input: t.i, message: "יש לכתוב או להקליט את התיקון" }]); return; }
    const previous = ed.read().items.filter((i) => i.description).map((i) => ({ kind: i.kind, description: i.description, amount: i.amount === null || i.amount === undefined ? null : String(i.amount) }));
    const task = await post(path, { text: t.i.value.trim(), previous });
    const d = task.result?.data;
    if (task.status !== "completed" || !d) { unclear(task); return; }
    redraw(d);
    announce("השורות עודכנו. בדקו אותן לפני השמירה");
  });
  return el("div", { class: "form" }, t.node, go);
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
// Say or type the price, "פענוח" fills editable rows, the professional corrects them (or says it again and parses again), and only then saves and sends.
// mode: "visit" = a treatment visit is set together with the estimate; "now" = the diagnosis visit is the treatment (the work is in progress) and the estimate asks for approval
export function estimateSheet({ w, cust, opener, saved, mode = null }) {
  const t = talkBox("es-say", "מה מחיר העבודה? אפשר להקליט או להקליד");
  const calc = el("button", { type: "button", class: "btn primary block", id: "es-calc" }, "חישוב ההצעה");
  const out = el("div", {});
  const dlg = openSheet(mode === "visit" ? "ביקור טיפול והצעת מחיר" : mode === "now" ? "מטפל עכשיו" : "הצעת מחיר", el("div", { class: "form" }, t.node, calc, out), opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(calc, async () => {
    if (!needText(t)) return;
    await loadProfile();
    const task = await post(`/work-orders/${w.id}/ai/estimate`, { text: t.i.value.trim() });
    const d = task.result?.data;
    if (task.status !== "completed" || !d) { unclear(task); card({ items: [], add_vat_source: "ai_inference" }); return; } // not understood: the question, and empty rows to type into
    card(d);
    announce("ההצעה מוכנה לבדיקה. אפשר לתקן כל שורה");
  });
  function card(d) {
    const ed = itemsEditor("es", d.items.length ? d.items : [{ kind: "part", description: "", amount: "" }]);
    const said = d.add_vat_source === "original";
    const vat = el("input", { type: "checkbox", id: "es-vat", name: "vat", ...((said ? d.add_vat : vatMode() !== "exempt") ? { checked: true } : {}) });
    const cap = el("input", { id: "es-cap", type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: d.overrun_cap || "" });
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "es-wa" });
    const vf = mode === "visit" ? visitFields({ none: false, id: "tv", only: "work" }) : null;
    const go = el("button", { type: "button", class: "btn primary block", id: "es-save" }, "שמירה ושליחה ללקוח");
    out.replaceChildren(ed.node, correctionBox("es-fix", ed, `/work-orders/${w.id}/ai/estimate`, (n) => card({ ...n, overrun_cap: n.overrun_cap || cap.value.trim() })),
      el("div", { class: "opt" }, vat, el("label", { for: "es-vat" }, "להוסיף מע\"מ")),
      el("div", { class: "field" }, el("label", { for: "es-cap" }, "חריגה מוסכמת עד ₪ (ריק = בלי)"), cap, micFor(cap, "חריגה מוסכמת", "amount"), el("span", { class: "error", id: "es-cap-err" })), vf?.node, wa.node, go);
    press(go, async () => {
      const { items, errs } = ed.read();
      const c = cap.value.trim().replace(",", ".");
      setError(cap, "");
      if (c && !amt(c)) errs.push({ input: cap, message: "יש להזין סכום תקין, או להשאיר ריק" });
      if (errs.length) { showErrors([cap, ...ed.inputs()], errs); return; }
      const v = vf ? vf.read() : null;
      if (vf && (!v || !v.kind)) { if (v) showErrors([document.getElementById("tv-date")], [{ input: document.getElementById("tv-date"), message: "יש להזין תאריך ושעה לביקור הטיפול" }]); return; }
      const ag = await post(`/work-orders/${w.id}/agreements`, { items, add_vat: vat.checked, is_estimate: true, ...(c ? { overrun_cap: amt(c) } : {}), terms: "הצעת מחיר" });
      await post(`/agreements/${ag.id}/submit`, { version: ag.version });
      did = true;
      const visit = v ? await post(`/work-orders/${w.id}/appointments`, { kind: "work", starts_at: v.starts_at }) : null;
      if (mode === "now") await api(`/work-orders/${w.id}`, { method: "PATCH", body: { status: "in_progress" } });
      let link = null, failed = null;
      if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: msgEstimate({ ...ag, visit, now: mode === "now" }) }); } catch (e) { failed = e.message; } }
      out.replaceChildren(el("p", { class: "tag" }, "✓ ההצעה נשמרה והוגשה ללקוח לאישור"),
        el("p", {}, link ? "וואטסאפ נפתח עם הודעה ללקוח." : failed ? `הקישור ללקוח לא נוצר: ${failed}` : "הלקוח עוד לא קיבל הודעה."), link ? waLinkNode(link) : null);
      announce("✓ ההצעה נשמרה");
    });
    ed.focusFirst();
  }
  return dlg;
}

// ---- an addition ----
// The same editor as the estimate. Each press of "פענוח" proposes rows from the text; the figures (VAT, the total, the overrun that is left) come from the server when it is saved.
export function changeSheet({ w, cust, opener, saved }) {
  const t = talkBox("ch-say", "מה התוספת ומה מחירה? אפשר להקליט או להקליד");
  const calc = el("button", { type: "button", class: "btn primary block", id: "ch-calc" }, "חישוב התוספת");
  const out = el("div", {});
  const dlg = openSheet("תוספת לעבודה", el("div", { class: "form" }, t.node, calc, out), opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(calc, async () => {
    if (!needText(t)) return;
    await loadProfile();
    const task = await post(`/work-orders/${w.id}/ai/change`, { text: t.i.value.trim() });
    const d = task.result?.data;
    if (task.status !== "completed" || !d) { unclear(task); card(null); return; }
    card(d);
    announce("התוספת מוכנה לבדיקה. אפשר לתקן כל שורה");
  });
  function card(d) {
    const first = d?.items?.length ? d.items : d?.net_amount ? [{ kind: "other", description: d.description, amount: d.net_amount }] : [{ kind: "part", description: "", amount: "" }];
    const ed = itemsEditor("ch", first), within = d?.suggestion === "within_overrun" && !!d.permission_id;
    const desc = el("input", { id: "ch-desc", type: "text", maxlength: 300, autocomplete: "off", value: d?.description || "" });
    const said = d?.add_vat_source === "original";
    const vat = el("input", { type: "checkbox", id: "ch-vat", name: "vat", ...((said ? d.add_vat : vatMode() !== "exempt") ? { checked: true } : {}) });
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "ch-wa" });
    const go = el("button", { type: "button", class: "btn primary block", id: "ch-save" }, within ? "הוספת התוספת" : "שליחה ללקוח לאישור");
    out.replaceChildren(el("div", { class: "field" }, el("label", { for: "ch-desc" }, "תיאור התוספת"), desc, micFor(desc, "תיאור התוספת", "text"), el("span", { class: "error", id: "ch-desc-err" })), ed.node, correctionBox("ch-fix", ed, `/work-orders/${w.id}/ai/change`, card),
      el("div", { class: "opt" }, vat, el("label", { for: "ch-vat" }, "להוסיף מע\"מ")),
      d ? el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "סך התוספת כולל מע\"מ (לפי מה שפוענח)"), money(d.gross_total))) : null,
      el("p", { class: within ? "tag" : "warn", id: "ch-where" }, within ? `בתוך החריגה המוסכמת. התוספת תתווסף ותוצג ללקוח כעדכון. נשארו ₪${d.overrun_remaining}.` : d ? "מעל החריגה המוסכמת. התוספת תישלח ללקוח לאישור." : "אין תוספת מפוענחת: מלאו את השורות. התוספת תישלח ללקוח לאישור."),
      el("p", { class: "mut" }, "שיניתם שורות? הסכום הסופי והבדיקה מול החריגה מחושבים מחדש בשמירה."), wa.node, go);
    press(go, async () => {
      const { items, errs } = ed.read(), description = desc.value.trim() || items.map((i) => i.description).join(", ");
      if (!description && !errs.length) errs.push({ input: desc, message: "יש להזין תיאור" });
      if (errs.length) { showErrors([desc, ...ed.inputs()], errs); return; }
      if (items.some((i) => i.amount === null)) { showErrors(ed.inputs(), [{ input: ed.inputs()[1], message: "בתוספת צריך סכום לכל פריט" }]); return; }
      const ch = await post(`/work-orders/${w.id}/changes`, { description, items, add_vat: vat.checked });
      did = true;
      // inside the agreed overrun only when the server's own figure fits what is left (the route checks again)
      const applied = !!d?.permission_id && d.overrun_remaining !== null && Number(ch.additional_amount) <= Number(d.overrun_remaining);
      if (applied) await post(`/changes/${ch.id}/apply-permission`, { permission_id: d.permission_id, version: ch.version, scope_confirmed: true });
      else await post(`/changes/${ch.id}/submit`, { version: ch.version });
      let link = null, failed = null;
      if (wa.on) {
        try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: async () => msgAddition({ items: ch.items || items, description, vat_rate: ch.vat_rate, vat_amount: ch.vat_amount, gross: ch.additional_amount, grand_total: (await billOf(w)).grand_total, approved: applied })() }); } catch (e) { failed = e.message; }
      }
      out.replaceChildren(el("p", { class: "tag" }, applied ? "✓ התוספת נוספה. הלקוח יראה אותה כעדכון בתוך החריגה." : `✓ התוספת נשלחה. ממתין לתשובה של ${cust.full_name}`),
        el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "סך התוספת כולל מע\"מ"), money(ch.additional_amount))),
        failed ? el("p", { class: "error" }, `הקישור ללקוח לא נוצר: ${failed}`) : null, link ? waLinkNode(link) : null);
      announce(applied ? "✓ התוספת נוספה" : "✓ התוספת נשלחה ללקוח");
    });
    ed.focusFirst();
  }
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
    if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: msgReschedule({ kind: moved.kind, oldAt: appt.starts_at, newAt: moved.starts_at, address }) }); } catch (e) { failed = e.message; } }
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
      if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: msgCompletion({ bill, title: w.title }) }); } catch (e) { failed = e.message; } }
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
    if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: async () => msgStarted({ bill: await billOf(w) })() }); } catch (e) { failed = e.message; } }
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
// the same messages again, built from the LATEST data
export const summaryMsg = (w) => async (prof) => msgCompletion({ bill: await billOf(w), title: w.title })(prof);

// after a diagnosis visit: the two ways on. Shown while there is a diagnosis visit, no treatment visit yet and the work has not started.
export function treatButtons({ w, cust, appts, again }) {
  const live = appts.filter((a) => a.status !== "cancelled" && a.status !== "declined");
  if (!live.some((a) => a.kind === "diagnosis") || live.some((a) => a.kind === "work") || w.status === "in_progress") return [];
  const b = (id, text, mode, cls) => { const x = el("button", { type: "button", class: `btn ${cls} block noprint`, id }, text); x.addEventListener("click", () => estimateSheet({ w, cust, opener: x, saved: again, mode })); return x; };
  return [b("next-visit-estimate", "קביעת ביקור טיפול + הצעת מחיר", "visit", "primary"), b("treat-now", "מטפל עכשיו", "now", "secondary")];
}
