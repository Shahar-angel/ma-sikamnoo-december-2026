// profile.html: full name, business name, phone. GET and PUT /profile. First login = no profile yet (404): empty form, then home.
import { goLogin, requireSession, signOut } from "./auth.js";
import { focusIfNavigated } from "./ui.js";
import { initMenu } from "./menu.js";
import { api } from "./api.js";
import { termsGate } from "./terms.js";
import { $, announce, clearAnnounce, el, focusHeading, openSheet, showErrors, stateBox } from "./dom.js";
import { micIcon, NOTE, profileFlow, talk } from "./agent.js";
import { micFor } from "./openform.js";

const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/; // same rule as the server
const form = $("#form"), fields = ["full_name", "business_name", "phone", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email"].map((id) => $("#" + id)), [name, biz, phone, aName, aPhone, aMail] = fields;
// every text field has the shared microphone (phone and e-mail words become digits and an address); typing stays
[[name, "שם מלא", "text"], [biz, "שם העסק", "text"], [phone, "טלפון", "phone"], [aName, "שם איש הקשר לנגישות", "text"], [aPhone, "טלפון איש הקשר לנגישות", "phone"], [aMail, "אימייל איש הקשר לנגישות", "email"]]
  .forEach(([input, label, kind]) => { const m = micFor(input, label, kind); if (m) input.after(m); });
const EMAIL_RE = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;
let first = false, busy = false;

function validate(v) {
  const e = [];
  const n = v.full_name.trim(), b = v.business_name.trim(), p = v.phone.trim();
  if (!n) e.push(["full_name", "יש להזין שם מלא"]);
  else if (n.length > 120) e.push(["full_name", "השם ארוך מדי. עד 120 תווים"]);
  if (b.length > 120) e.push(["business_name", "שם העסק ארוך מדי. עד 120 תווים"]);
  if (p && !PHONE_RE.test(p)) e.push(["phone", "מספר הטלפון אינו תקין. ספרות, רווחים ומקף, ו-+ בתחילה. למשל 050-1234567"]);
  const an = v.a11y_contact_name.trim(), ap = v.a11y_contact_phone.trim(), am = v.a11y_contact_email.trim();
  if (!an) e.push(["a11y_contact_name", "יש להזין שם איש קשר לנגישות"]);
  else if (an.length > 120) e.push(["a11y_contact_name", "השם ארוך מדי. עד 120 תווים"]);
  if (!ap) e.push(["a11y_contact_phone", "יש להזין טלפון של איש הקשר לנגישות"]);
  else if (!PHONE_RE.test(ap)) e.push(["a11y_contact_phone", "מספר הטלפון אינו תקין. למשל 050-1234567"]);
  if (!am) e.push(["a11y_contact_email", "יש להזין אימייל של איש הקשר לנגישות"]);
  else if (!EMAIL_RE.test(am) || am.length > 254) e.push(["a11y_contact_email", "כתובת האימייל אינה תקינה"]);
  return e;
}

if (requireSession("profile")) {
  termsGate("profile");
  initMenu();
  focusIfNavigated();
  $("#signout").addEventListener("click", async () => { await signOut(); goLogin(); });
  $("#why").addEventListener("click", (ev) => openSheet("למה מבקשים את הפרטים", el("p", {}, "השם והטלפון מופיעים ללקוחות שלכם כשהם מקבלים הצעה או חשבון. את שם העסק אפשר להשאיר ריק."), ev.currentTarget));
  const voice = $("#voice");
  voice.prepend(micIcon());
  voice.addEventListener("click", () => {
    const show = () => { $("#talk").replaceChildren(); form.hidden = false; voice.hidden = false; voice.focus(); };
    form.hidden = true; voice.hidden = true;
    const back = () => { const b = el("button", { type: "button", class: "link", id: "back" }, "חזרה להקלדה"); b.addEventListener("click", show); return b; };
    talk($("#talk"), profileFlow({ back, saved: async () => { await load(); announce("✓ הפרטים נשמרו"); } }), { note: NOTE, autoMic: true });
  });
  load();
}

async function load() {
  const box = $("#content"), hadFocus = box.contains(document.activeElement); // a retry button was just pressed
  clearAnnounce();
  form.hidden = true; $("#voice").hidden = true; $("#talk").replaceChildren();
  box.replaceChildren(stateBox("loading", "טוענים…"));
  try {
    const p = await api("/profile");
    name.value = p.full_name ?? ""; biz.value = p.business_name ?? ""; phone.value = p.phone ?? "";
    aName.value = p.a11y_contact_name ?? ""; aPhone.value = p.a11y_contact_phone ?? ""; aMail.value = p.a11y_contact_email ?? "";
    $(p.vat_mode === "exempt" ? "#vat_exempt" : "#vat_add").checked = true;
    $(p.diagnosis_enabled === false ? "#diag_off" : "#diag_on").checked = true;
  } catch (e) {
    if (e.status === 401) return;
    if (e.status !== 404) { box.replaceChildren(stateBox(e.retry ? "offline" : "error", e.message, load)); if (hadFocus) focusHeading(); return; }
    first = true; // no profile yet
  }
  box.replaceChildren();
  form.hidden = false;
  if (first) announce("ברוכים הבאים. מלאו את השם כדי להמשיך.");
  else $("#voice").hidden = false; // by voice only once a profile exists: the proposal is stored for this user, and the first save creates the row
  if (hadFocus) focusHeading();
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (busy) return;
  clearAnnounce();
  const errors = validate({ full_name: name.value, business_name: biz.value, phone: phone.value, a11y_contact_name: aName.value, a11y_contact_phone: aPhone.value, a11y_contact_email: aMail.value }).map(([k, message]) => ({ input: $("#" + k), message }));
  showErrors(fields, errors);
  if (errors.length) return;
  busy = true; $("#submit").setAttribute("aria-disabled", "true");
  try {
    await api("/profile", { method: "PUT", body: { full_name: name.value.trim(), business_name: biz.value.trim() || null, phone: phone.value.trim() || null, a11y_contact_name: aName.value.trim(), a11y_contact_phone: aPhone.value.trim(), a11y_contact_email: aMail.value.trim(), vat_mode: $("#vat_exempt").checked ? "exempt" : "add", diagnosis_enabled: !$("#diag_off").checked } });
    if (first) { location.replace("/pages/home.html"); return; }
    announce("✓ הפרטים נשמרו");
  } catch (e) {
    if (e.status === 401) return;
    announce(e.message, { error: true });
    if (e.refetch) load(); // 409: show what the server has now
  } finally { busy = false; $("#submit").removeAttribute("aria-disabled"); }
});
