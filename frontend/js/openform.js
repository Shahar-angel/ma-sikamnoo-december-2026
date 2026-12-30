// The "הסוכן הבין" card for opening as an editable form: every field can be changed in place before "נכון". Nothing is saved here:
// read() returns the draft that open.js stores in sessionStorage, and open.js creates everything only at its final button.
import { api } from "./api.js";
import { announce, el, setError, showErrors } from "./dom.js";
import { micIcon } from "./agent.js";
import { fmtDT } from "./ui.js";
import { attachMic, canRecord } from "./voice.js";
import { feeFields, visitFields } from "./visit.js";
import { diagOn, vatMode } from "./wrap.js";

const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/; // same rule as the server
const MONEY_RE = /^[0-9]{1,10}(\.[0-9]{1,2})?$/;
const KINDS = [["part", "חלק"], ["labor", "עבודה"], ["other", "אחר"]];
const money = (v) => (MONEY_RE.test(v) && Number(v) > 0 ? Number(v).toFixed(2) : null);

// Per-field re-record: the recognized text REPLACES the field. Phone and price words become digits on the server (the agent's own helpers); hidden when the browser has no recognizer.
export function micFor(input, label, kind, { long = false } = {}) {
  if (!canRecord()) return null;
  const b = el("button", { type: "button", class: "btn secondary mic-btn", "aria-label": `הקלטה מחדש: ${label}` }, micIcon());
  attachMic(b, async (v) => {
    if (kind !== "text") { try { v = (await api("/ai/field-text", { method: "POST", body: { kind, text: v } })).value || v; } catch { /* typing always works: keep the words as said */ } }
    input.value = v; input.dispatchEvent(new Event("input", { bubbles: true }));
    announce(`הוקלט: ${v}`); input.focus();
  }, { long });
  return b;
}

// the diagnosis visits are off: whatever the sentence said about one is a visit for the work (same time), and there is no fee
const noDiagnosis = (d) => ({ ...d, diagnosis: null, work: d.work || (d.diagnosis ? { kind: "work", starts_at: d.diagnosis.starts_at, local: d.diagnosis.local } : null), visit_kind: d.visit_kind === "diagnosis" ? "work" : d.visit_kind });

export function openForm(d) {
  if (!diagOn()) d = noDiagnosis(d);
  const dirty = new Set(); // what was changed by hand: a later voice correction never overwrites it (update below)
  const field = (input, label, hint, kind, micLabel) => el("div", { class: "field" }, el("label", { for: input.id }, label), hint, input, kind ? micFor(input, micLabel || label, kind) : null, el("span", { class: "error", id: input.id + "-err" }));
  const text = (id, label, v, extra = {}, kind = "text") => { const i = el("input", { id, name: id, type: "text", maxlength: 300, autocomplete: "off", value: v || "", ...extra }); return { i, node: field(i, label, null, kind) }; };
  const name = text("f-name", "שם הלקוח", d.customer_name.value, { maxlength: 120 });
  const phone = text("f-phone", "טלפון", d.customer_phone.value, { type: "tel", dir: "ltr", inputmode: "tel", maxlength: 30 }, "phone");
  const addr = text("f-addr", "כתובת", d.address.value);
  const title = text("f-title", "הבעיה", d.title.value, { maxlength: 200 });
  const note = el("textarea", { id: "f-note", name: "f-note", rows: 2, maxlength: 500 }); note.value = d.internal_note || "";
  const noteNode = field(note, "הערה פנימית (לא נשלחת ללקוח)", null, "text", "הערה פנימית");

  // items: each row is a small group with its own labels; "הסרת פריט" removes it
  const list = el("div", { class: "items-edit" });
  let n = 0;
  const rows = [];
  function addItem(it = { kind: "part", description: "", amount: "" }) {
    const k = n++, no = rows.length + 1;
    const kind = el("select", { id: `f-i${k}-kind`, name: `kind${k}` }, ...KINDS.map(([v, t]) => el("option", { value: v, ...(v === it.kind ? { selected: true } : {}) }, t)));
    const desc = el("input", { id: `f-i${k}-desc`, name: `desc${k}`, type: "text", maxlength: 200, autocomplete: "off", value: it.description || "" });
    const amount = el("input", { id: `f-i${k}-amt`, name: `amt${k}`, type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: it.amount || "" });
    const rm = el("button", { type: "button", class: "btn secondary" }, "הסרת פריט");
    const box = el("fieldset", { class: "choices item-edit" }, el("legend", {}, `פריט`), field(kind, "סוג"), field(desc, "תיאור", null, "text", `תיאור פריט ${no}`), field(amount, "סכום ב-₪, לפני מע\"מ", null, "amount", `מחיר פריט ${no}`), rm);
    const row = { kind, desc, amount, box };
    rows.push(row); list.append(box);
    rm.addEventListener("click", () => {
      dirty.add("items");
      const at = rows.indexOf(row); rows.splice(at, 1); box.remove();
      (rows[at] || rows[at - 1])?.desc.focus() ?? addBtn.focus();
    });
  }
  for (const it of d.items) addItem(it);
  const addBtn = el("button", { type: "button", class: "btn secondary" }, "הוספת פריט");
  addBtn.addEventListener("click", () => { dirty.add("items"); addItem(); rows[rows.length - 1].desc.focus(); });

  let said = d.add_vat_source === "original"; const exempt = vatMode() === "exempt"; // words in the text beat the profile's default
  let start = said ? d.add_vat : !exempt && d.add_vat;
  const vat = el("input", { type: "checkbox", id: "f-vat", name: "f-vat", ...(start ? { checked: true } : {}) });
  const vatNode = el("div", { class: "opt" }, vat, el("label", { for: "f-vat" }, "להוסיף מע\"מ" + (d.items.length && !said && !exempt ? " (לא נאמר, בדקו)" : "")),
    ...(exempt && !said ? [el("p", { class: "mut", id: "f-vat-note" }, "עוסק פטור, בלי מע\"מ")] : []));

  // Diagnosis visits OFF: no choice at all, only "קביעת מועד לעבודה". ON: exactly two, "ביקור אבחון" or "מעבר ישיר לעבודה". (No "בלי ביקור": an empty date is allowed, with the warning.)
  const diag = diagOn();
  const makeVisit = () => visitFields({ kind: d.diagnosis ? "diagnosis" : d.work ? "work" : d.visit_kind || null, iso: (d.diagnosis || d.work)?.starts_at, id: "o", none: false, only: diag ? null : "work", labels: { work: diag ? "מעבר ישיר לעבודה" : "קביעת מועד לעבודה" } });
  const makeFee = () => feeFields({ net: d.diagnosis?.net_amount || "", vat: d.diagnosis ? !!d.diagnosis.add_vat : null, id: "f-fee" }); // free until "בתשלום" is chosen: a price never appears by itself
  let visit = makeVisit(), fee = makeFee(), feeNode = fee.node;
  const syncFee = () => { feeNode.hidden = visit.kind !== "diagnosis"; };
  visit.node.addEventListener("change", syncFee); syncFee();

  const notice = d.ai_fallback || d.engine !== "ai" ? el("p", { class: "warn", id: "ai-fallback" }, "הובן בכללים (הבינה המלאכותית לא זמינה)") : el("p", { class: "mut", id: "ai-engine" }, "הובן בעזרת בינה מלאכותית");
  const IL_PHONE = /^(?:\+972|972|0)(?:5[0-9]{8}|[2-489][0-9]{7})$/; // the server's rule: a kept-as-said wrong phone is marked, the professional fixes it
  const badPhone = () => phone.i.value.trim() && !IL_PHONE.test(phone.i.value.replace(/[\s-]/g, ""));
  if (badPhone()) setError(phone.i, "הטלפון לא נראה תקין (מספר ספרות שגוי). תקנו אותו");
  phone.i.addEventListener("input", () => setError(phone.i, ""));
  const unsure = d.unsure_note ? el("p", { class: "warn", id: "ai-unsure" }, d.unsure_note) : null;
  const node = el("div", { class: "open-form" }, notice, unsure, name.node, phone.node, addr.node, title.node, noteNode,
    el("h3", {}, "פריטים ומחירים"), el("p", { class: "mut" }, "הצעת המחיר תישמר כטיוטה, עוד לא אושרה על ידי הלקוח."), list, addBtn, vatNode, visit.node, feeNode);

  for (const type of ["input", "change"]) node.addEventListener(type, (ev) => {
    const t = ev.target;
    dirty.add(t.closest(".items-edit") ? "items" : t.closest(".visit-fields") ? "visit" : feeNode.contains(t) ? "fee" : t.id);
  });
  // a newer proposal of the same job (a spoken correction): fills everything that was not changed by hand
  function update(next) {
    d = diagOn() ? next : noDiagnosis(next);
    const put = (i, v) => { if (!dirty.has(i.id)) i.value = v || ""; };
    put(name.i, d.customer_name.value); put(phone.i, d.customer_phone.value); put(addr.i, d.address.value); put(title.i, d.title.value); put(note, d.internal_note);
    if (!dirty.has("items")) { rows.length = 0; list.replaceChildren(); for (const it of d.items) addItem(it); }
    said = d.add_vat_source === "original"; start = said ? d.add_vat : !exempt && d.add_vat;
    if (!dirty.has("f-vat")) vat.checked = !!start;
    if (!dirty.has("visit")) { const v = makeVisit(); visit.node.replaceWith(v.node); visit = v; visit.node.addEventListener("change", syncFee); }
    if (!dirty.has("fee")) { const f = makeFee(); feeNode.replaceWith(f.node); fee = f; feeNode = f.node; }
    syncFee();
    setError(phone.i, badPhone() ? "הטלפון לא נראה תקין (מספר ספרות שגוי). תקנו אותו" : "");
  }
  // what is on the card now, for the spoken summary (no validation, no error marks)
  function peek() {
    const date = visit.node.querySelector("input[type=date]").value, time = visit.node.querySelector("input[type=time]").value;
    return { name: name.i.value.trim(), phone: phone.i.value.trim(), address: addr.i.value.trim(), title: title.i.value.trim(),
      when: date && time ? `${date.split("-").reverse().join(".")} בשעה ${time}` : "", question: d.question || "",
      items: rows.map((r) => ({ description: r.desc.value.trim(), amount: money(r.amount.value.trim().replace(",", ".")) })).filter((i) => i.description && i.amount).slice(0, 50) };
  }

  function read() {
    const errors = [], all = [name.i, phone.i, addr.i, title.i, note, fee.input, ...rows.flatMap((r) => [r.desc, r.amount])];
    for (const i of all) setError(i, "");
    if (phone.i.value.trim() && (!PHONE_RE.test(phone.i.value.trim()) || badPhone())) errors.push({ input: phone.i, message: "הטלפון אינו תקין, למשל 050-1234567" });
    const items = [];
    for (const r of rows) {
      const desc = r.desc.value.trim(), amt = r.amount.value.trim().replace(",", ".");
      if (!desc && !amt) continue; // an empty row is dropped
      if (!desc) errors.push({ input: r.desc, message: "יש להזין תיאור לפריט" });
      else if (!money(amt)) errors.push({ input: r.amount, message: "יש להזין סכום תקין, למשל 120 או 120.50" });
      else items.push({ kind: r.kind.value, description: desc, amount: money(amt) });
    }
    if (errors.length) { showErrors(all, errors); return null; }
    const pay = visit.kind === "diagnosis" ? fee.read() : { net: null, vat: false };
    if (!pay) return null;
    const v = visit.read();
    if (!v) return null;
    const when = v.kind ? { starts_at: v.starts_at, local: fmtDT(v.starts_at) } : null;
    return {
      prefill: { title: title.i.value.trim(), description: d.description.value || "", address: addr.i.value.trim(), customer_name: name.i.value.trim(), customer_phone: phone.i.value.trim(), internal_note: note.value.trim(), items, add_vat: vat.checked, add_vat_source: vat.checked === start ? d.add_vat_source : "original" }, // the source is kept to the next screen; a changed box is the professional's own word
      diagnosis: v.kind === "diagnosis" ? { kind: "diagnosis", ...when, net_amount: pay.net, add_vat: !!pay.net && pay.vat } : null,
      work: v.kind === "work" ? { kind: "work", ...when } : null,
    };
  }
  return { node, read, update, peek };
}
