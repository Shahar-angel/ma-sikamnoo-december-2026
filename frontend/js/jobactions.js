// What the professional does next in a job: a note on a visit that has passed, a price estimate, an addition, a new time for a visit, and the finish.
// Every amount comes from the server (the AI routes propose, the normal routes save); a sheet only edits what was proposed. Speech is optional: typing always works.
import { api } from "./api.js";
import { announce, clearAnnounce, el, openSheet, setError, showErrors, put } from "./dom.js";
import { micFor } from "./openform.js";
import { fmtDT, grp, money, row, stateTag, rate } from "./ui.js";
import { draft } from "./steps.js";
import { itemsEditor, amt } from "./itemsedit.js";
import { msgAddition, msgCompletion, msgEstimate, msgReschedule, msgStarted, msgVisit } from "./messages.js";
import { sendWa, visitFields, waLinkNode, waOption } from "./visit.js";
import { requestedBox } from "./reqtime.js";
import { loadProfile, vatMode } from "./wrap.js";

const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };

const post = (path, body) => api(path, { method: "POST", body });
const billOf = (w) => api(`/work-orders/${w.id}/bill`);

// a textarea with its own mic
function talkBox(id, label, value = "", long = false) {
  const i = el("textarea", { id, name: id, rows: 3, maxlength: 1500 }); i.defaultValue = value; // a prefilled text is not unsaved input (ui.js quiet)
  return { i, node: el("div", { class: "field" }, el("label", { for: id }, label), i, micFor(i, label, "text", { long }), el("span", { class: "error", id: id + "-err" })) };
}
// A correction by words: "הברז 250 לא 200", "תוסיף עוד אטם 30". The rows on the sheet are sent with the sentence; the server returns them after the correction.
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
export function press(btn, fn) {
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
  const t = talkBox(`n-${appt.id}`, "מה היה בביקור?", "", true); // visit notes are spoken at length: up to 120 s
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

// ---- estimate: the screen "שליחת הצעת מחיר" ----
// est: the latest estimate (a draft from the opening call, one that is out, or one the customer declined) or null.
// The screen opens PREFILLED from it: send it as it is, or change lines by voice or typing (the editor and the correction box), then send it to the customer
// for approval over WhatsApp. A draft in progress is kept in sessionStorage, so back / reload bring the same rows.
export const lineRows = (a) => [...(a.items || []).map((i) => row(`${KIND[i.kind] || i.kind}: ${i.description}`, i.amount === null || i.amount === undefined ? "עוד לא ידוע" : money(i.amount))),
  ...(a.add_vat ? [row(`מע"מ ${rate(a.vat_rate)}%`, money(a.vat_amount))] : []), row("סך הכול", money(a.total_amount), "total")];

// revised: an earlier estimate was rejected, so the one that goes out is "הצעת מחיר מעודכנת" (in the message and on the customer's page)
export function estimatePanel({ w, cust, est, saved, revised = false }) {
  const root = el("div", { class: "stage-panel estimate-screen", role: "group", "aria-labelledby": "est-h" }, el("h2", { id: "est-h" }, "שליחת הצעת מחיר"));
  const store = draft(`est:${w.id}`);
  const out = el("div", { class: "form" });
  let keeper = null;
  root.append(out);
  root.addEventListener("input", () => keeper?.()); root.addEventListener("change", () => keeper?.());
  const done = (n) => { root.removeAttribute("data-editing"); keeper = null; out.replaceChildren(...n.filter(Boolean)); };
  const fromEst = (a) => ({ items: (a.items || []).map((i) => ({ kind: i.kind, description: i.description, amount: i.amount === null ? "" : i.amount })), add_vat: !!a.add_vat, add_vat_source: "original", overrun_cap: a.overrun_cap || "" });

  // one send: the agreement is submitted (when it is still a draft), the customer gets the WhatsApp message with the portal link
  async function sendOut(ag, wa) {
    let link = null, failed = null;
    if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: msgEstimate({ ...ag, revised }) }); } catch (e) { failed = e.message; } }
    store.clear();
    announce(failed ? `✓ ההצעה נשלחה. הקישור ללקוח לא נוצר: ${failed}` : "✓ ההצעה נשלחה ללקוח לאישור");
    saved();
  }

  // the first look at a draft (prefilled from the opening call) or at a rejected estimate
  function summary(a) {
    const rejected = a.status === "rejected";
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "es-wa" });
    const go = el("button", { type: "button", class: `btn ${rejected ? "secondary" : "primary"} block`, id: "es-send" }, rejected ? "שליחה שוב כמו שהיא" : "שליחה ללקוח לאישור בוואטסאפ");
    const edit = el("button", { type: "button", class: `btn ${rejected ? "primary" : "secondary"} block`, id: "es-edit" }, "עריכת ההצעה");
    press(go, async () => {
      const ag = rejected ? await post(`/work-orders/${w.id}/agreements`, { items: a.items, add_vat: a.add_vat, is_estimate: true, ...(a.overrun_cap ? { overrun_cap: a.overrun_cap } : {}), terms: "הצעת מחיר" }) : a;
      const sent = await post(`/agreements/${ag.id}/submit`, { version: ag.version });
      await sendOut({ ...sent, items: sent.items || ag.items, total_amount: sent.total_amount ?? ag.total_amount }, wa);
    });
    edit.addEventListener("click", () => editor(fromEst(a)));
    done([el("p", { class: rejected ? "warn" : "mut" }, rejected ? `${cust.full_name} לא אישר/ה את ההצעה. אפשר לערוך אותה ולשלוח שוב.` : "ההצעה מהשיחה הראשונה. עוד לא נשלחה ללקוח."),
      el("ul", { class: "receipt" }, ...lineRows(a)), wa.node, ...(rejected ? [edit, go] : [go, edit])]);
  }

  // the estimate is out: wait for the customer; send again, or change it (it is withdrawn, then a new one is sent)
  function waiting(a) {
    const again = resendButton({ id: "resend-estimate", text: "שליחה חוזרת בוואטסאפ", w, cust, body: msgEstimate({ ...a, revised }) });
    const change = el("button", { type: "button", class: "btn secondary block", id: "es-change" }, "שינוי ההצעה");
    press(change, async () => { await post(`/agreements/${a.id}/withdraw`, {}); editor(fromEst(a), "ההצעה הקודמת בוטלה אצל הלקוח. אחרי העריכה תישלח הצעה חדשה."); });
    done([stateTag("hold", "נשלחה ללקוח, ממתינה לתשובה"), el("ul", { class: "receipt" }, ...lineRows(a)), again, change]);
  }

  // say or type the price: "חישוב ההצעה" proposes rows (the server's parser), the editor is where they are corrected
  function say() {
    const t = talkBox("es-say", "מה מחיר העבודה? אפשר להקליט או להקליד");
    const calc = el("button", { type: "button", class: "btn primary block", id: "es-calc" }, "חישוב ההצעה");
    const manual = el("button", { type: "button", class: "btn secondary block", id: "es-manual" }, "להקליד פריטים ידנית");
    t.i.addEventListener("input", () => store.save({ text: t.i.value }));
    const prior = store.load(); if (prior?.text) t.i.value = prior.text;
    press(calc, async () => {
      if (!needText(t)) return;
      await loadProfile();
      const task = await post(`/work-orders/${w.id}/ai/estimate`, { text: t.i.value.trim() });
      const d = task.result?.data;
      if (task.status !== "completed" || !d) { unclear(task); editor({ items: [], add_vat_source: "ai_inference" }); return; } // not understood: the question, and empty rows to type into
      editor(d);
      announce("ההצעה מוכנה לבדיקה. אפשר לתקן כל שורה");
    });
    manual.addEventListener("click", () => editor({ items: [], add_vat_source: "ai_inference" }));
    done([el("p", { class: "mut" }, "אמרו את המחיר, או הקלידו פריטים. אחרי החישוב אפשר לתקן כל שורה."), t.node, calc, manual]);
  }

  // the rows, editable: by hand, by re-saying, or by a correction in words ("הברז 250 לא 200")
  function editor(d, note) {
    root.setAttribute("data-editing", "1");
    const ed = itemsEditor("es", d.items.length ? d.items : [{ kind: "part", description: "", amount: "" }]);
    const said = d.add_vat_source === "original";
    const vat = el("input", { type: "checkbox", id: "es-vat", name: "vat", ...((said ? d.add_vat : vatMode() !== "exempt") ? { checked: true } : {}) });
    const cap = el("input", { id: "es-cap", type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: d.overrun_cap || "" });
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "es-wa" });
    const go = el("button", { type: "button", class: "btn primary block", id: "es-save" }, "שמירה ושליחה ללקוח");
    keeper = () => store.save({ items: ed.raw(), add_vat: vat.checked, add_vat_source: "original", overrun_cap: cap.value }); // a draft survives back and reload
    keeper = null;
    done([note ? el("p", { class: "mut" }, note) : null, ed.node, correctionBox("es-fix", ed, `/work-orders/${w.id}/ai/estimate`, (n) => { editor({ ...n, overrun_cap: n.overrun_cap || cap.value.trim() }); keeper(); }),
      el("div", { class: "opt" }, vat, el("label", { for: "es-vat" }, "להוסיף מע\"מ")),
      el("div", { class: "field" }, el("label", { for: "es-cap" }, "חריגה מוסכמת עד ₪ (ריק = בלי)"), cap, micFor(cap, "חריגה מוסכמת", "amount"), el("span", { class: "error", id: "es-cap-err" })), wa.node, go]);
    press(go, async () => {
      const { items, errs } = ed.read();
      const c = cap.value.trim().replace(",", ".");
      setError(cap, "");
      if (c && !amt(c)) errs.push({ input: cap, message: "יש להזין סכום תקין, או להשאיר ריק" });
      if (errs.length) { showErrors([cap, ...ed.inputs()], errs); return; }
      const ag = await post(`/work-orders/${w.id}/agreements`, { items, add_vat: vat.checked, is_estimate: true, ...(c ? { overrun_cap: amt(c) } : {}), terms: "הצעת מחיר" });
      const sent = await post(`/agreements/${ag.id}/submit`, { version: ag.version });
      await sendOut({ ...sent, items: sent.items || ag.items || items }, wa);
    });
    ed.focusFirst();
  }

  const prior = store.load();
  if (est && est.status === "pending") waiting(est);
  else if (prior?.items?.length) editor({ ...prior, items: prior.items });
  else if (est && (est.status === "draft" || est.status === "rejected")) summary(est);
  else say();
  return root;
}

// ---- an addition ----
// The same editor as the estimate. Each press of "פענוח" proposes rows from the text; the figures (VAT, the total, the overrun that is left) come from the server when it is saved.
// edit: a sent addition being changed: the same sheet, filled with what was sent; saving makes a new version (the old one can no longer be approved)
export function changeSheet({ w, cust, opener, saved, edit = null }) {
  const t = talkBox("ch-say", "מה התוספת ומה מחירה? אפשר להקליט או להקליד");
  const calc = el("button", { type: "button", class: "btn primary block", id: "ch-calc" }, "חישוב התוספת");
  const out = el("div", {});
  const dlg = openSheet(edit ? "עדכון התוספת" : "תוספת לעבודה", el("div", { class: "form" }, edit ? null : t.node, edit ? null : calc, out), opener);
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
    const ed = itemsEditor("ch", first), within = !edit && d?.suggestion === "within_overrun" && !!d.permission_id;
    const desc = el("input", { id: "ch-desc", type: "text", maxlength: 300, autocomplete: "off", value: d?.description || "" });
    const said = d?.add_vat_source === "original";
    const vat = el("input", { type: "checkbox", id: "ch-vat", name: "vat", ...((said ? d.add_vat : vatMode() !== "exempt") ? { checked: true } : {}) });
    const wa = waOption({ phone: cust.phone, hasVisit: true, id: "ch-wa" });
    const go = el("button", { type: "button", class: "btn primary block", id: "ch-save" }, edit ? "שמירה ושליחה ללקוח" : within ? "הוספת התוספת" : "שליחה ללקוח לאישור");
    out.replaceChildren(el("div", { class: "field" }, el("label", { for: "ch-desc" }, "תיאור התוספת"), desc, micFor(desc, "תיאור התוספת", "text"), el("span", { class: "error", id: "ch-desc-err" })), ed.node, correctionBox("ch-fix", ed, `/work-orders/${w.id}/ai/change`, card),
      el("div", { class: "opt" }, vat, el("label", { for: "ch-vat" }, "להוסיף מע\"מ")),
      d && !edit ? el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "סך התוספת כולל מע\"מ (לפי מה שפוענח)"), money(d.gross_total))) : null,
      el("p", { class: within ? "tag" : "warn", id: "ch-where" }, edit ? "הגרסה החדשה תישלח ללקוח לאישור. את הקודמת כבר לא יהיה אפשר לאשר." : within ? `בתוך החריגה המוסכמת. התוספת תתווסף ותוצג ללקוח כעדכון. נשארו ₪${grp(d.overrun_remaining)}.` : d ? "מעל החריגה המוסכמת. התוספת תישלח ללקוח לאישור." : "אין תוספת מפוענחת: מלאו את השורות. התוספת תישלח ללקוח לאישור."),
      edit ? null : el("p", { class: "mut" }, "שיניתם שורות? הסכום הסופי והבדיקה מול החריגה מחושבים מחדש בשמירה."), wa.node, go);
    press(go, async () => {
      const { items, errs } = ed.read(), description = desc.value.trim() || items.map((i) => i.description).join(", ");
      if (!description && !errs.length) errs.push({ input: desc, message: "יש להזין תיאור" });
      if (errs.length) { showErrors([desc, ...ed.inputs()], errs); return; }
      if (items.some((i) => i.amount === null)) { showErrors(ed.inputs(), [{ input: ed.inputs()[1], message: "בתוספת צריך סכום לכל פריט" }]); return; }
      did = true; // also when a later call fails: closing the sheet shows what is there (a saved, unsent draft stays on its card)
      const body = { description, items, add_vat: vat.checked };
      const ch = edit ? await api(`/changes/${edit.id}`, { method: "PATCH", body }) : await post(`/work-orders/${w.id}/changes`, body);
      // inside the agreed overrun only when the server's own figure fits what is left (the route checks again)
      const applied = !edit && !!d?.permission_id && d.overrun_remaining !== null && Number(ch.additional_amount) <= Number(d.overrun_remaining);
      if (applied) await post(`/changes/${ch.id}/apply-permission`, { permission_id: d.permission_id, version: ch.version, scope_confirmed: true });
      else await post(`/changes/${ch.id}/submit`, { version: ch.version });
      let link = null, failed = null;
      if (wa.on) {
        try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: async () => { const bill = await billOf(w); return msgAddition({ ...ch, items: ch.items || items, description, approved_total: bill.total, grand_total: bill.grand_total, approved: applied })(); } }); } catch (e) { failed = e.message; }
      }
      put(out, el("p", { class: "tag" }, applied ? "✓ התוספת נוספה. הלקוח יראה אותה כעדכון בתוך החריגה." : `✓ התוספת נשלחה. ממתין לתשובה של ${cust.full_name}`),
        el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "סך התוספת כולל מע\"מ"), money(ch.additional_amount))),
        failed ? el("p", { class: "error" }, `הקישור ללקוח לא נוצר: ${failed}`) : null, link ? waLinkNode(link) : null);
      announce(applied ? "✓ התוספת נוספה" : "✓ התוספת נשלחה ללקוח");
    });
    ed.focusFirst();
  }
  if (edit) card({ description: edit.description, add_vat: edit.add_vat, add_vat_source: "original", items: edit.items?.length ? edit.items : [{ kind: "other", description: edit.description, amount: edit.net_amount ?? edit.additional_amount }] });
  return dlg;
}

// ---- a new time for a visit ----
export function rescheduleSheet({ w, appt, cust, address, opener, saved }) {
  const f = visitFields({ kind: appt.kind, iso: appt.starts_at, none: false, id: "rs", only: appt.kind, skip: appt.id });
  const wa = waOption({ phone: cust.phone, hasVisit: true, id: "rs-wa" });
  const go = el("button", { type: "button", class: "btn primary block", id: "rs-save" }, "שינוי המועד");
  const edit = el("div", { class: "form", id: "rs-edit" }, f.node, go);
  const ask = requestedBox(appt, edit); // the customer asked for another time: it is shown first, accepted in one tap
  const form = el("div", { class: "form" }, ...(ask ? [ask.node, wa.node, edit] : [f.node, wa.node, go]));
  const dlg = openSheet("שינוי מועד", form, opener);
  let did = false;
  dlg.addEventListener("close", () => { if (did) saved(); });
  const move = async (starts_at) => {
    const moved = await post(`/appointments/${appt.id}/reschedule`, { version: appt.version, starts_at });
    did = true;
    let link = null, failed = null;
    if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: msgReschedule({ ...moved, oldAt: appt.starts_at, newAt: moved.starts_at, address: moved.location || address }) }); } catch (e) { failed = e.message; } }
    put(form, el("p", { class: "tag" }, `✓ המועד שונה ל-${fmtDT(moved.starts_at)}`),
      el("p", {}, link ? "וואטסאפ נפתח עם המועד החדש לאישור הלקוח." : failed ? `הקישור ללקוח לא נוצר: ${failed}` : "הלקוח עוד לא קיבל הודעה."), link ? waLinkNode(link) : null);
    announce("✓ המועד שונה");
  };
  if (ask) press(ask.accept, () => move(appt.requested_starts_at));
  press(go, async () => {
    const v = f.read();
    if (!v) return;
    if (!v.kind) { showErrors([document.getElementById("rs-date")], [{ input: document.getElementById("rs-date"), message: "יש להזין תאריך ושעה" }]); return; }
    await move(v.starts_at);
  });
  return dlg;
}

// the one detail of a job that no other sheet sets
export function addressSheet({ w, opener, saved }) {
  const input = el("input", { id: "ad-address", name: "address", type: "text", maxlength: 300, autocomplete: "street-address" });
  const go = el("button", { type: "submit", class: "btn primary block", id: "ad-save" }, "שמירת הכתובת");
  const form = el("form", { class: "form", novalidate: true, method: "post" }, el("div", { class: "field" }, el("label", { for: input.id }, "כתובת העבודה"), input, el("span", { class: "error", id: "ad-address-err" })), go);
  const dlg = openSheet("כתובת העבודה", form, opener);
  press(go, async () => {
    const address = input.value.trim();
    if (!address) { showErrors([input], [{ input, message: "יש להזין כתובת" }]); return; }
    await api(`/work-orders/${w.id}`, { method: "PATCH", body: { address } });
    announce("✓ הכתובת נשמרה");
    dlg.close(); saved();
  });
  return dlg;
}

// ---- finish: a short summary, the job done, the bill ----
export function finishSheet({ w, cust, opener, saved }) {
  const t = talkBox("fi-say", "מה עשיתם? משפט או שניים", "", true);
  const calc = el("button", { type: "button", class: "btn primary block", id: "fi-calc" }, "ניסוח הסיכום");
  const out = el("div", {});
  const dlg = openSheet("סיום העבודה", el("div", { class: "form" }, t.node, calc, out), opener);
  let did = false, completed = w.status === "completed"; // a finished job that still lacks its summary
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
      put(out, el("p", { class: "tag" }, "✓ העבודה הושלמה"), el("ul", { class: "receipt" }, el("li", { class: "rrow total" }, el("span", {}, "החשבון, סך הכול"), money(bill.total))),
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
    put(form, el("p", { class: "tag" }, "✓ העבודה בביצוע"),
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

// ---- "תיקון ושליחה שוב": the customer said no to the request. One sheet filled with what was sent; change the time, the estimate or both, and send ONE new request.
// appt: the declined visit (or null); est: the rejected estimate (or null). What was not changed goes again as it was: the same time is a new visit (the declined one stays in the history).
export function fixSheet({ w, cust, appt, est, opener, saved }) {
  const f = appt ? visitFields({ kind: appt.kind, iso: appt.starts_at, none: false, id: "fx", only: appt.kind, skip: appt.id }) : null;
  const ed = est ? itemsEditor("fx", (est.items || []).map((i) => ({ kind: i.kind, description: i.description, amount: i.amount ?? "" }))) : null;
  const vat = est ? el("input", { type: "checkbox", id: "fx-vat", name: "vat", ...(est.add_vat ? { checked: true } : {}) }) : null;
  const cap = est ? el("input", { id: "fx-cap", type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: est.overrun_cap || "" }) : null;
  const wa = waOption({ phone: cust.phone, hasVisit: true, id: "fx-wa" });
  const go = el("button", { type: "button", class: "btn primary block", id: "fx-send" }, "שליחה ללקוח");
  const form = el("div", { class: "form" }, f?.node, ed?.node,
    ed ? el("div", { class: "opt" }, vat, el("label", { for: "fx-vat" }, "להוסיף מע\"מ")) : null,
    ed ? el("div", { class: "field" }, el("label", { for: "fx-cap" }, "חריגה מוסכמת עד ₪ (ריק = בלי)"), cap, el("span", { class: "error", id: "fx-cap-err" })) : null, wa.node, go);
  const dlg = openSheet("תיקון ושליחה שוב", form, opener);
  let sentEst = null, sentVisit = null, did = false; // a failure in the middle: pressing again does only what is left
  dlg.addEventListener("close", () => { if (did) saved(); });
  press(go, async () => {
    const v = f?.read();
    if (f && !v) return;
    if (ed && !sentEst) {
      const { items, errs } = ed.read();
      const c = cap.value.trim().replace(",", ".");
      setError(cap, "");
      if (c && !amt(c)) errs.push({ input: cap, message: "יש להזין סכום תקין, או להשאיר ריק" });
      if (errs.length) { showErrors([cap, ...ed.inputs()], errs); return; }
      const ag = await post(`/work-orders/${w.id}/agreements`, { items, add_vat: vat.checked, is_estimate: true, ...(c ? { overrun_cap: amt(c) } : {}), terms: "הצעת מחיר" });
      const sent = await post(`/agreements/${ag.id}/submit`, { version: ag.version });
      sentEst = { ...sent, items: sent.items || items }; did = true;
    }
    if (f && !sentVisit) {
      sentVisit = Date.parse(v.starts_at) === Date.parse(appt.starts_at)
        ? await post(`/work-orders/${w.id}/appointments`, { kind: appt.kind, starts_at: v.starts_at, duration_minutes: appt.duration_minutes, ...(appt.note ? { note: appt.note } : {}), ...(appt.net_amount ? { net_amount: appt.net_amount, add_vat: appt.add_vat } : {}) })
        : await post(`/appointments/${appt.id}/reschedule`, { version: appt.version, starts_at: v.starts_at });
      did = true;
    }
    let link = null, failed = null;
    if (wa.on) { try { link = await sendWa({ woId: w.id, phone: cust.phone, name: cust.full_name, body: sentVisit ? msgVisit(sentVisit) : msgEstimate({ ...sentEst, revised: true }) }); } catch (e) { failed = e.message; } }
    put(form, el("p", { class: "tag" }, "✓ נשמר ומחכה לתשובת הלקוח"), el("p", {}, link ? "וואטסאפ נפתח עם ההודעה ללקוח." : failed ? `הקישור ללקוח לא נוצר: ${failed}` : "הלקוח עוד לא קיבל הודעה."), ...(link ? [waLinkNode(link)] : []));
    announce("✓ נשלח ללקוח");
  });
  return dlg;
}
