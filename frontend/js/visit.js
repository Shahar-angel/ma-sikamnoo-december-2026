// Visits: the date/time fields (Israel time), the WhatsApp offer ("לשלוח ללקוח לאישור"), and the "קביעת ביקור" sheet used by the customer card and the job file.
// Nothing is sent by the app itself: the portal link is created and wa.me opens with a ready message; the professional presses send in WhatsApp.
import { api } from "./api.js";
import { micIcon } from "./agent.js";
import { announce, clearAnnounce, el, openSheet, setError, showErrors } from "./dom.js";
import { fmtDT, fmtT, ilDate, ilInstant } from "./ui.js";
import { fullText, msgVisit } from "./messages.js";
import { loadProfile } from "./wrap.js";

const pad = (n) => String(n).padStart(2, "0");
const post = (path, body) => api(path, { method: "POST", body });
export const VISIT_KIND = { diagnosis: "ביקור אבחון", work: "ביקור עבודה" };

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

// A mic button (the browser's SpeechRecognition, Hebrew); null when the browser has none: the typed input stays.
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
function speechButton(label, onText) {
  if (!SR) return null;
  const b = el("button", { type: "button", class: "btn secondary mic-btn", "aria-label": label }, micIcon());
  let rec = null;
  b.addEventListener("click", () => {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.lang = "he-IL"; rec.interimResults = false; rec.maxAlternatives = 1;
    b.setAttribute("aria-pressed", "true"); announce("מקליטים: מועד הביקור");
    rec.onresult = (res) => onText(String(res.results?.[0]?.[0]?.transcript || ""));
    rec.onerror = () => announce("ההקלטה לא הצליחה. אפשר להקליד", { error: true });
    rec.onend = () => { rec = null; b.removeAttribute("aria-pressed"); };
    try { rec.start(); } catch { rec = null; b.removeAttribute("aria-pressed"); }
  });
  return b;
}

// The visit part of a form. none=true adds "בלי ביקור". read() -> {kind: null} (no visit), {kind, starts_at}, or null (an error is shown).
export function visitFields({ kind = null, iso = null, none = true, id = "v", only = null } = {}) {
  const parts = iso ? ilParts(iso) : { date: "", time: "" };
  const opts = [["diagnosis", VISIT_KIND.diagnosis], ["work", VISIT_KIND.work], ...(none ? [["none", "בלי ביקור"]] : [])];
  if (only) opts.splice(0, opts.length, ...opts.filter(([v]) => v === only)); // one kind only (a treatment visit): a single radio, already chosen
  const cur = only || kind || (none ? "none" : "diagnosis");
  const fs = el("fieldset", { class: "choices" }, el("legend", {}, "ביקור"),
    ...opts.map(([v, t], i) => el("div", { class: "opt" }, el("input", { type: "radio", name: id + "-kind", id: `${id}-kind${i}`, value: v, ...(v === cur ? { checked: true } : {}) }), el("label", { for: `${id}-kind${i}` }, t))));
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
      if (fs.querySelector("input:checked").value === "none") { const d = fs.querySelector('input[value="diagnosis"]'); d.checked = true; d.dispatchEvent(new Event("change", { bubbles: true })); }
      date.dispatchEvent(new Event("input", { bubbles: true }));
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
  fs.addEventListener("change", sync); date.addEventListener("input", sync); time.addEventListener("input", sync);
  sync();
  const node = el("div", { class: "visit-fields" }, fs, sayRow, when, warn);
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
  const [{ url }, m, prof] = await Promise.all([post(`/work-orders/${woId}/portal-link`), loadProfile().then((p) => body(p)), loadProfile()]);
  const link = waUrl(phone, fullText(m, name, prof, url));
  if (!link) throw new Error("אין טלפון תקין ללקוח");
  window.open(link, "_blank", "noopener"); // with noopener the browser returns null even when it opened: a refusal cannot be seen, so the result sheet always shows the button too
  return link;
}

// A visit (diagnosis or work) for the customer's approval; message = the builder to use (a visit, or the opening with its estimate).
export const sendForApproval = ({ woId, phone, name, appt, address, message }) => sendWa({ woId, phone, name, body: message || msgVisit({ kind: appt.kind, starts_at: appt.starts_at, address }) });

export const waLinkNode = (link) => el("a", { href: link, target: "_blank", rel: "noopener", class: "btn secondary block" }, "פתיחת וואטסאפ (אם לא נפתח)");

// "קביעת ביקור": a sheet with kind, date, time and the WhatsApp offer. saved() runs when the sheet is closed after a visit was set.
export function visitSheet({ woId, phone, name, address, opener, saved }) {
  const f = visitFields({ none: false, id: "sv" }), wa = waOption({ phone, hasVisit: false, id: "sv-wa" });
  const go = el("button", { type: "submit", class: "btn primary block" }, "קביעת הביקור");
  const form = el("form", { class: "form", novalidate: true, method: "post" }, f.node, wa.node, go);
  const dlg = openSheet("קביעת ביקור", form, opener);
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
    busy = true; go.setAttribute("aria-disabled", "true");
    try {
      const appt = await post(`/work-orders/${woId}/appointments`, { kind: v.kind, starts_at: v.starts_at });
      did = true;
      let link = null, failed = null;
      if (wa.on) { try { link = await sendForApproval({ woId, phone, name, appt, address }); } catch (e) { failed = e.message; } }
      form.replaceChildren(el("p", { class: "tag" }, `✓ ${VISIT_KIND[appt.kind]} נקבע ל-${fmtDT(appt.starts_at)}`),
        el("p", {}, link ? "וואטסאפ נפתח עם הודעה ללקוח. הביקור ממתין לאישור שלו." : failed ? `הביקור נקבע, אבל הקישור ללקוח לא נוצר: ${failed}` : "הביקור נקבע. הלקוח עוד לא קיבל כלום."),
        link ? waLinkNode(link) : null);
      announce("✓ הביקור נקבע");
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
  return dlg;
}

