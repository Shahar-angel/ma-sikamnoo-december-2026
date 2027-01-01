// Visits: the date/time fields (Israel time), the WhatsApp offer ("לשלוח ללקוח לאישור"), and the "קביעת ביקור" sheet used by the customer card and the job file.
// Nothing is sent by the app itself: the portal link is created and wa.me opens with a ready message; the professional presses send in WhatsApp.
import { api } from "./api.js";
import { micIcon } from "./agent.js";
import { attachMic, canRecord } from "./voice.js";
import { announce, clearAnnounce, el, openSheet, setError, showErrors, put } from "./dom.js";
import { fmtDT, fmtT, grp, ilDate, ilInstant, newWindow } from "./ui.js";
import { LABEL, VISIT_KIND, fullText, inviteLines, msgVisit, withRequest } from "./messages.js";
import { diagOn, loadProfile, vatMode, wrapText } from "./wrap.js";
import { VISIT_BUTTON } from "./stage.js";

const pad = (n) => String(n).padStart(2, "0");
const post = (path, body) => api(path, { method: "POST", body });
export { VISIT_KIND };

// an instant -> the Israeli date and time for the two inputs
export function ilParts(iso) { const t = ilDate(new Date(iso)); return { date: `${t.y}-${pad(t.m)}-${pad(t.d)}`, time: fmtT(iso) }; }

// date + time inputs (Israel wall clock) -> a UTC ISO string, or {error}
export function toInstant(date, time) {
  const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date), t = /^(\d{2}):(\d{2})$/.exec(time);
  if (!d || !t) return { error: "יש להזין תאריך ושעה" };
  const iso = ilInstant(+d[1], +d[2], +d[3], +t[1], +t[2]);
  const ms = Date.parse(iso);
  if (!(ms > Date.now())) return { error: "המועד חייב להיות בעתיד" };
  if (ms > Date.now() + 730 * 864e5) return { error: "המועד רחוק מדי, עד שנתיים קדימה" };
  return { iso };
}

// A mic button (the shared recorder, Hebrew); null when nothing can record: the typed input stays.
function speechButton(label, onText) {
  if (!canRecord()) return null;
  const b = el("button", { type: "button", class: "btn secondary mic-btn", "aria-label": label }, micIcon());
  attachMic(b, onText);
  return b;
}

// The visit part of a form. none=true adds "בלי ביקור". read() -> {kind: null} (no visit), {kind, starts_at}, or null (an error is shown).
// labels: { diagnosis, work } replaces the words of the radios (the opening: "מעבר ישיר לעבודה", or "קביעת מועד לעבודה" when there is no diagnosis visit at all).
export function visitFields({ kind = null, iso = null, none = true, id = "v", only = null, labels = {}, skip = null } = {}) {
  const parts = iso ? ilParts(iso) : { date: "", time: "" };
  const diag = diagOn();
  const opts = [...(diag || kind === "diagnosis" || only === "diagnosis" ? [["diagnosis", labels.diagnosis || VISIT_KIND.diagnosis]] : []), ["work", labels.work || VISIT_KIND.work], ...(none ? [["none", "בלי ביקור"]] : [])];
  if (only) opts.splice(0, opts.length, ...opts.filter(([v]) => v === only)); // one kind only (the stage decides): a single radio, already chosen, shown as plain text
  const cur = only || (kind === "diagnosis" && !diag ? "work" : kind) || (none ? "none" : diag ? "diagnosis" : "work");
  const fs = el("fieldset", { class: "choices" }, el("legend", {}, "ביקור"),
    ...opts.map(([v, t], i) => el("div", { class: opts.length === 1 ? "opt single" : "opt" }, el("input", { type: "radio", name: id + "-kind", id: `${id}-kind${i}`, value: v, ...(v === cur ? { checked: true } : {}), ...(opts.length === 1 ? { hidden: true } : {}) }), el("label", { for: `${id}-kind${i}` }, t))));
  const date = el("input", { id: id + "-date", name: id + "-date", type: "date", value: parts.date }), time = el("input", { id: id + "-time", name: id + "-time", type: "time", value: parts.time });
  const field = (input, label) => el("div", { class: "field" }, el("label", { for: input.id }, label), input, el("span", { class: "error", id: input.id + "-err" }));
  const when = el("div", { class: "visit-when" }, field(date, "תאריך הביקור"), field(time, "שעה"));
  const warn = el("p", { class: "warn", id: id + "-warn" }, "לא נקבע מועד לביקור");
  // free speech or text for the moment ("מחר בעשר"): the server parses it with the Hebrew helpers (no model); the date and time inputs stay editable
  const say = el("input", { id: id + "-say", name: id + "-say", type: "text", maxlength: 300, autocomplete: "off", placeholder: "מחר בעשר" });
  const apply = async (text) => {
    text = String(text || "").trim();
    if (!text) return;
    try {
      const r = await api("/ai/field-text", { method: "POST", body: { kind: "datetime", text } });
      if (!r.date && !r.time) { announce("לא הבנתי את המועד. אפשר להקליד תאריך ושעה", { error: true }); return; }
      if (r.date) date.value = r.date;
      if (r.time) time.value = r.time;
      if (fs.querySelector("input:checked").value === "none") { const d = fs.querySelector('input[value="diagnosis"]') || fs.querySelector('input[value="work"]'); d.checked = true; d.dispatchEvent(new Event("change", { bubbles: true })); }
      date.dispatchEvent(new Event("input", { bubbles: true }));
      look();
      say.value = "";
      announce(`הוקלט: ${[r.date && r.date.split("-").reverse().join("."), r.time].filter(Boolean).join(" ")}${r.date && r.time ? "" : ". חסר " + (r.date ? "שעה" : "תאריך")}`);
      (r.date && !r.time ? time : date).focus();
    } catch (err) { announce(err.message || "לא הצלחנו להבין את המועד", { error: true }); }
  };
  say.addEventListener("keydown", (k) => { if (k.key === "Enter") { k.preventDefault(); apply(say.value); } });
  say.addEventListener("change", () => apply(say.value));
  const mic = speechButton("הקלטה: מועד הביקור", apply);
  const sayRow = el("div", { class: "field visit-say" }, el("label", { for: say.id }, "או לכתוב: מחר בעשר"), say, mic);
  const sync = () => {
    const k = fs.querySelector("input:checked").value;
    when.hidden = k === "none";
    warn.hidden = k !== "none" && !!date.value && !!time.value;
  };
  // a time that touches another visit (approved, or still waiting) is said in one line; it never blocks
  const clash = el("p", { class: "warn", id: id + "-clash", role: "status", hidden: true });
  let asked = "";
  const look = async () => {
    const r = date.value && time.value && fs.querySelector("input:checked").value !== "none" ? toInstant(date.value, time.value) : {};
    if (r.iso === asked) return;
    asked = r.iso; clash.hidden = true;
    if (!r.iso) return;
    const at = Date.parse(r.iso), day = 864e5;
    try {
      const out = await api(`/appointments?${new URLSearchParams({ from: new Date(at - day).toISOString(), to: new Date(at + day).toISOString(), limit: "100" })}`);
      const hit = out.items.find((a) => a.id !== skip && (a.status === "confirmed" || a.status === "proposed") && Date.parse(a.starts_at) < at + 36e5 && at < Date.parse(a.starts_at) + (a.duration_minutes || 60) * 6e4);
      if (!hit || asked !== r.iso) return;
      clash.textContent = `שימו לב: ב-${fmtT(hit.starts_at)} כבר יש ביקור אצל ${hit.customer_name || "לקוח"}${hit.status === "proposed" ? " (מחכה לאישור)" : ""}.`;
      clash.hidden = false;
    } catch { /* a warning only: without an answer there is nothing to say */ }
  };
  fs.addEventListener("change", sync); date.addEventListener("input", sync); time.addEventListener("input", sync);
  for (const i of [fs, date, time]) i.addEventListener("change", look);
  sync();
  const node = el("div", { class: "visit-fields" }, fs, sayRow, when, warn, clash);
  const read = () => {
    const k = fs.querySelector("input:checked").value;
    setError(date, ""); setError(time, "");
    if (k === "none" || (!date.value && !time.value)) return { kind: null }; // no time: allowed, with the warning
    const r = toInstant(date.value, time.value);
    if (r.error) { showErrors([date, time], [{ input: !date.value ? date : !time.value ? time : date, message: r.error }]); return null; }
    return { kind: k, starts_at: r.iso };
  };
  return { node, read, get kind() { return fs.querySelector("input:checked").value; }, get hasTime() { return fs.querySelector("input:checked").value !== "none" && !!date.value && !!time.value; } };
}

// The price of a diagnosis visit: "בלי תשלום" is chosen until "בתשלום" is, so a price is never there by itself. read() -> { net, vat } | { error } ; node
export function feeFields({ net = "", vat = null, id = "fee" } = {}) {
  const paid = !!net;
  const radio = (v, i, text, on) => el("div", { class: "opt" }, el("input", { type: "radio", name: id + "-pay", id: `${id}-pay${i}`, value: v, ...(on ? { checked: true } : {}) }), el("label", { for: `${id}-pay${i}` }, text));
  const amount = el("input", { id: `${id}-amt`, name: `${id}-amt`, type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: net || "" });
  const vatBox = el("input", { type: "checkbox", id: `${id}-vat`, name: `${id}-vat`, ...((vat === null ? vatMode() !== "exempt" : vat) ? { checked: true } : {}) });
  const fs = el("fieldset", { class: "choices", id: `${id}-set` }, el("legend", {}, "תשלום על ביקור האבחון"), radio("free", 0, "בלי תשלום", !paid), radio("paid", 1, "בתשלום", paid));
  const when = el("div", { class: "fee-when", hidden: !paid },
    el("div", { class: "field" }, el("label", { for: amount.id }, "עלות הביקור ב-₪, לפני מע\"מ"), amount, speechButton("הקלטה: עלות הביקור", async (t) => {
      let v = t; try { v = (await api("/ai/field-text", { method: "POST", body: { kind: "amount", text: t } })).value || t; } catch { /* typing always works */ }
      amount.value = v; amount.dispatchEvent(new Event("input", { bubbles: true })); announce(`הוקלט: ${v}`);
    }), el("span", { class: "error", id: `${amount.id}-err` })),
    el("div", { class: "opt" }, vatBox, el("label", { for: vatBox.id }, "להוסיף מע\"מ")));
  fs.addEventListener("change", () => { when.hidden = fs.querySelector("input:checked").value !== "paid"; });
  const read = () => {
    setError(amount, "");
    if (fs.querySelector("input:checked").value !== "paid") return { net: null, vat: false };
    const v = amount.value.trim().replace(",", ".");
    if (!/^[0-9]{1,10}(\.[0-9]{1,2})?$/.test(v) || !(Number(v) > 0)) { showErrors([amount], [{ input: amount, message: "יש להזין את עלות הביקור, למשל 150, או לבחור בלי תשלום" }]); return null; }
    return { net: Number(v).toFixed(2), vat: vatBox.checked };
  };
  return { node: el("div", { class: "fee-fields" }, fs, when), read, input: amount };
}

// ---- WhatsApp ----
// 050-1234567 / +972501234567 -> wa.me link with the text, or null when the number is not usable
export function waUrl(phone, text) {
  let d = String(phone || "").replace(/[^0-9+]/g, "");
  d = d.startsWith("+") ? d.slice(1) : d.startsWith("00") ? d.slice(2) : d.startsWith("0") ? "972" + d.slice(1) : d;
  return /^[0-9]{9,15}$/.test(d) ? `https://wa.me/${d}?text=${encodeURIComponent(text)}` : null;
}

// The checkbox "לשלוח ללקוח לאישור בוואטסאפ": on by default; disabled with the reason when there is no visit or no usable phone.
export function waOption({ phone, hasVisit, id = "wa" }) {
  let cur = phone;
  const ok = hasVisit && !!waUrl(phone, "x");
  const why = !hasVisit ? "אין ביקור לשלוח. קבעו מועד כדי לשלוח ללקוח." : !ok ? "אין טלפון תקין ללקוח, ולכן אי אפשר לשלוח בוואטסאפ." : "";
  const text = (p) => "לשלוח ללקוח לאישור בוואטסאפ" + (waUrl(p, "x") ? ` (שליחה אל ${p})` : "");
  const lab = el("label", { for: id }, text(cur));
  const box = el("input", { type: "checkbox", id, name: id, ...(ok ? { checked: true } : { disabled: true }), "aria-describedby": id + "-why" });
  const node = el("div", { class: "opt" }, box, lab);
  const note = el("p", { class: "mut", id: id + "-why" }, why);
  return { node: el("div", { class: "wa-option" }, node, note), get on() { return box.checked && !box.disabled; }, update(hasVisitNow, newPhone) { // the visit fields changed, or the phone became known
    if (newPhone !== undefined) { cur = newPhone; lab.textContent = text(cur); }
    const can = hasVisitNow && !!waUrl(cur, "x");
    if (can && box.disabled) box.checked = true; // it becomes possible: on by default again
    box.disabled = !can; if (!can) box.checked = false;
    note.textContent = !hasVisitNow ? "אין ביקור לשלוח. קבעו מועד כדי לשלוח ללקוח." : !can ? "אין טלפון תקין ללקוח, ולכן אי אפשר לשלוח בוואטסאפ." : "";
  } };
}

// Creates the customer's portal link and opens WhatsApp with a ready message. Returns the wa.me link (shown too, in case the browser blocks the new tab).
// body(profile) -> { body, label } from messages.js (it may be async); the link goes alone on the last line.
export async function sendWa({ woId, phone, name, body }) {
  // the link and the profile are fetched together with the message body: the shorter the wait after the press, the likelier the browser still lets WhatsApp open
  const [{ url, invite_url }, own, prof, job, request] = await Promise.all([post(`/work-orders/${woId}/portal-link`), loadProfile().then((p) => body(p)), loadProfile(), api(`/work-orders/${woId}`), api(`/work-orders/${woId}/request`)]);
  if (own.label === LABEL.approve && request.expired) throw new Error("המועד של הביקור כבר עבר. קבעו מועד חדש ואז שלחו");
  const m = withRequest(own, request);
  const link = waUrl(phone, fullText(m, name, prof, url, job, invite_url));
  if (!link) throw new Error("אין טלפון תקין ללקוח");
  window.open(link, "_blank", "noopener"); // with noopener the browser returns null even when it opened: a refusal cannot be seen, so the result sheet always shows the button too
  return link;
}

// the invitation on its own, from the customer's card
export async function sendInvite(customer, prof) {
  const { invite_url } = await post(`/customers/${customer.id}/app/invite`);
  const link = waUrl(customer.phone, wrapText(inviteLines(invite_url), customer.full_name, prof));
  if (!link) throw new Error("אין טלפון תקין ללקוח");
  window.open(link, "_blank", "noopener");
  return link;
}

// A visit (diagnosis or work) for the customer's approval; message = the builder to use (a visit, or the opening with its estimate).
export const sendForApproval = ({ woId, phone, name, appt, address, message }) => sendWa({ woId, phone, name, body: message || msgVisit({ ...appt, address: appt.location || address }) });

// every send's result shows this button
export function waLinkNode(link) {
  const out = document.createDocumentFragment();
  out.append(el("a", { href: link, target: "_blank", rel: "noopener", class: "btn secondary block" }, "פתיחת וואטסאפ (אם לא נפתח)", newWindow()));
  return out;
}

// ONE scheduling sheet: its title, the kind of the visit and the message all follow the stage ("קביעת ביקור אבחון" before the estimate, "קביעת מועד לעבודה" after).
// kind: "diagnosis" | "work". saved() runs when the sheet is closed after a visit was set.
export function visitSheet({ woId, phone, name, address, opener, saved, kind = "work" }) {
  kind = kind === "diagnosis" && !diagOn() ? "work" : kind;
  const f = visitFields({ none: false, id: "sv", only: kind }), wa = waOption({ phone, hasVisit: false, id: "sv-wa" });
  const fee = kind === "diagnosis" ? feeFields({ id: "sv-fee" }) : null;
  const note = el("input", { id: "sv-note", name: "note", type: "text", maxlength: 300, autocomplete: "off", placeholder: "להביא סולם" });
  const noteField = el("div", { class: "field" }, el("label", { for: note.id }, "הערה לביקור, למשל מה להביא (לא חובה)"), note);
  const go = el("button", { type: "submit", class: "btn primary block", id: "sv-go" }, kind === "diagnosis" ? "קביעת ביקור האבחון" : "קביעת המועד");
  const form = el("form", { class: "form", novalidate: true, method: "post" }, f.node, fee?.node, noteField, wa.node, go);
  const dlg = openSheet(VISIT_BUTTON[kind], form, opener);
  let did = false, busy = false;
  const refresh = () => wa.update(f.hasTime);
  form.addEventListener("input", refresh); form.addEventListener("change", refresh);
  dlg.addEventListener("close", () => { if (did) saved?.(); });
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    clearAnnounce();
    const v = f.read();
    if (!v) return;
    if (!v.kind) { showErrors([document.getElementById("sv-date"), document.getElementById("sv-time")], [{ input: document.getElementById("sv-date"), message: "יש להזין תאריך ושעה" }]); return; }
    const pay = fee ? fee.read() : { net: null, vat: false };
    if (!pay) return;
    busy = true; go.setAttribute("aria-disabled", "true");
    try {
      const appt = await post(`/work-orders/${woId}/appointments`, { kind: v.kind, starts_at: v.starts_at, ...(note.value.trim() ? { note: note.value.trim() } : {}), ...(pay.net ? { net_amount: pay.net, add_vat: pay.vat } : {}) });
      did = true;
      let link = null, failed = null;
      if (wa.on) { try { link = await sendForApproval({ woId, phone, name, appt, address }); } catch (e) { failed = e.message; } }
      put(form, el("p", { class: "tag" }, `✓ ${VISIT_KIND[appt.kind]} נקבע ל-${fmtDT(appt.starts_at)}${appt.fee_total ? `, עלות הביקור ₪${grp(appt.fee_total)}${appt.add_vat ? " כולל מע\"מ" : ""}` : ""}`),
        el("p", {}, link ? "וואטסאפ נפתח עם הודעה ללקוח. הביקור ממתין לאישור שלו." : failed ? `הביקור נקבע, אבל הקישור ללקוח לא נוצר: ${failed}` : "הביקור נקבע. הלקוח עוד לא קיבל כלום."),
        link ? waLinkNode(link) : null);
      announce("✓ הביקור נקבע");
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
  return dlg;
}

