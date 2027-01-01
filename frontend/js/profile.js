// profile.html: the business details (name, business, phone, e-mail, website) and the accessibility contact. GET and PUT /profile. First login = no profile yet (404): empty form, then home.
// One microphone per group (it fills the fields, which stay editable), the e-mails have their own English-only microphone, the website is typed only.
import { goLogin, requireSession, signOut } from "./auth.js";
import { agentBoot, focusIfNavigated } from "./ui.js";
import { agentOn, framed, talkToAgent } from "./agentbar.js";
import { initMenu } from "./menu.js";
import { api } from "./api.js";
import { termsGate } from "./terms.js";
import { $, announce, clearAnnounce, el, focusHeading, openSheet, setError, showErrors, stateBox } from "./dom.js";
import { micIcon } from "./agent.js";
import { attachMic, canRecord } from "./voice.js";
import { isEmail, normUrl } from "./profilefields.js";
import { askDevice, notifyDevice, notifyOff } from "./notify.js";

const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/; // same rule as the server
const form = $("#form"), fields = ["full_name", "business_name", "phone", "owner_email", "website", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email"].map((id) => $("#" + id)),
  [name, biz, phone, ownerMail, website, aName, aPhone, aMail] = fields;

// A microphone for a GROUP of fields: one recording, the server reads it (the profile rules of the voice agent) and fills every field it heard; the rest stay as they are.
// The owner corrects by typing, or records the group again, and saves with the one button. map: { part said by the server: [input, its name] }
function groupMic(kind, label, slot, map) {
  if (!canRecord()) return;
  const b = el("button", { type: "button", class: "btn secondary mic-btn", id: slot.id.replace("-field", ""), "aria-label": label }, micIcon(), "הקלטה");
  attachMic(b, async (text) => {
    let f;
    try { f = (await api("/ai/field-text", { method: "POST", body: { kind, text } })).fields || {}; } catch (e) { if (e.status !== 401) announce("ההקלטה לא הצליחה. אפשר להקליד", { error: true }); return false; }
    const got = Object.keys(map).filter((k) => f[k]);
    if (!got.length) { announce("לא הבנו את הפרטים. אפשר להגיד שוב או להקליד", { error: true }); return false; }
    for (const k of got) { map[k][0].value = f[k]; setError(map[k][0], ""); map[k][0].dispatchEvent(new Event("input", { bubbles: true })); }
    const missing = Object.keys(map).filter((k) => !f[k] && !map[k][0].value.trim()).map((k) => map[k][1]);
    announce(`הוקלטו: ${got.map((k) => `${map[k][1]} ${f[k]}`).join(", ")}.${missing.length ? ` עוד חסר: ${missing.join(", ")}. אפשר להקליד או להקליט שוב.` : " אפשר לתקן בהקלדה או בהקלטה חוזרת, ואז לשמור."}`);
  });
  slot.append(b);
}
groupMic("profile", "הקלטה: פרטי בעל העסק (שם, שם העסק וטלפון)", $("#biz-mic-field"), { full_name: [name, "שם"], business_name: [biz, "שם העסק"], phone: [phone, "טלפון"] });
groupMic("person", "הקלטה: איש הקשר לנגישות (שם וטלפון)", $("#a11y-mic-field"), { name: [aName, "שם"], phone: [aPhone, "טלפון"] });

// An e-mail has its own recording, English only: "shahar at gmail dot com" becomes shahar@gmail.com. Anything that is not an address (a Hebrew word, a cut sentence) fills nothing.
function emailMic(input, label) {
  if (!canRecord()) return;
  const b = el("button", { type: "button", class: "btn secondary mic-btn", "aria-label": `הקלטה באנגלית: ${label}` }, micIcon(), "הקלטה באנגלית");
  attachMic(b, async (text) => {
    let v = "";
    try { v = (await api("/ai/field-text", { method: "POST", body: { kind: "email", text } })).value || ""; } catch (e) { if (e.status === 401) return false; }
    if (!isEmail(v)) { announce("לא הבנו כתובת אימייל באנגלית. אמרו שוב, למשל name at gmail dot com, או הקלידו.", { error: true }); input.focus(); return false; }
    input.value = v; setError(input, ""); input.dispatchEvent(new Event("input", { bubbles: true })); announce(`הוקלט: ${v}`);
  }, { lang: "en" });
  input.after(b);
}
emailMic(ownerMail, "אימייל שלכם");
emailMic(aMail, "אימייל איש הקשר לנגישות");
let first = false, busy = false, device = null; // the notification block of this device: only while the saved choice is "yes"
const yes = $("#notif_yes"), no = $("#notif_no");
fields.push(yes);
function showDevice(on) {
  if (!on) { $("#push-slot").replaceChildren(); device = null; }
  else if (!device) { device = notifyDevice(); $("#push-slot").replaceChildren(device.node); }
}

// The accessibility contact starts as the business owner (the coordinator may be the owner): while a contact field is still empty or was only filled by this default, it follows the details above.
// Anything the owner types or records there is theirs from then on.
const MIRROR = [[name, aName], [phone, aPhone], [ownerMail, aMail]];
const follow = () => { for (const [src, dst] of MIRROR) if (!dst.dataset.own) { dst.value = src.value.trim() || dst.dataset.start || ""; } };
for (const [src, dst] of MIRROR) { src.addEventListener("input", follow); dst.addEventListener("input", () => { dst.dataset.own = "1"; }); } // the default is set from code, which fires no input event

function validate(v) {
  const e = [];
  const n = v.full_name.trim(), b = v.business_name.trim(), p = v.phone.trim();
  if (!n) e.push(["full_name", "יש להזין שם מלא"]);
  else if (n.length > 120) e.push(["full_name", "השם ארוך מדי. עד 120 תווים"]);
  if (b.length > 120) e.push(["business_name", "שם העסק ארוך מדי. עד 120 תווים"]);
  if (p && !PHONE_RE.test(p)) e.push(["phone", "מספר הטלפון אינו תקין. ספרות, רווחים ומקף, ו-+ בתחילה. למשל 050-1234567"]);
  const om = v.owner_email.trim();
  if (om && !isEmail(om)) e.push(["owner_email", "כתובת האימייל אינה תקינה. באנגלית בלבד, למשל name@gmail.com"]);
  if (v.website.trim() && normUrl(v.website) === undefined) e.push(["website", "כתובת האתר אינה תקינה. למשל example.co.il"]);
  const an = v.a11y_contact_name.trim(), ap = v.a11y_contact_phone.trim(), am = v.a11y_contact_email.trim();
  if (!an) e.push(["a11y_contact_name", "יש להזין שם איש קשר לנגישות"]);
  else if (an.length > 120) e.push(["a11y_contact_name", "השם ארוך מדי. עד 120 תווים"]);
  if (!ap) e.push(["a11y_contact_phone", "יש להזין טלפון של איש הקשר לנגישות"]);
  else if (!PHONE_RE.test(ap)) e.push(["a11y_contact_phone", "מספר הטלפון אינו תקין. למשל 050-1234567"]);
  if (!am) e.push(["a11y_contact_email", "יש להזין אימייל של איש הקשר לנגישות"]);
  else if (!isEmail(am)) e.push(["a11y_contact_email", "כתובת האימייל אינה תקינה. באנגלית בלבד, למשל name@gmail.com"]);
  if (!yes.checked && !no.checked) e.push(["notif_yes", "בחרו אם לקבל התראות לטלפון: כן או לא"]);
  return e;
}

if (requireSession("profile")) {
  termsGate("profile");
  initMenu();
  focusIfNavigated();
  agentBoot(); // the agent is there from the first entry, before there is a profile
  agentEntry();
  $("#signout").addEventListener("click", async () => { keep({}); await signOut(); goLogin(); });
  $("#why").addEventListener("click", (ev) => openSheet("למה מבקשים את הפרטים", el("p", {}, "השם והטלפון מופיעים ללקוחות שלכם כשהם מקבלים הצעה או חשבון. את שם העסק אפשר להשאיר ריק."), ev.currentTarget));
  load();
}

// The clear way in to the agent from this screen (the bar's button alone was not seen). Inside the conversation's frame it is already running.
function agentEntry() {
  if (framed || !agentOn()) return;
  const b = el("button", { type: "button", class: "btn primary block", id: "agent-profile" }, "למלא או לעדכן עם הסוכן");
  b.addEventListener("click", talkToAgent);
  $("#agent-entry").append(el("div", { class: "card" }, b, el("p", { class: "hint" }, "אומרים בקול את הפרטים, או מה לשנות, והסוכן ממלא. שומרים רק אחרי שבדקתם.")));
}

// What was typed (or recorded) and not saved survives the screen reloading around it (a conversation with the agent reloads this screen):
// name -> [typed value, what was saved when it was typed]. A field that was saved meanwhile (by the agent) shows the saved value, and says so.
const DRAFT = "ms.profileDraft";
let saved = {};
const draft = () => { try { return JSON.parse(sessionStorage.getItem(DRAFT)) || {}; } catch { return {}; } };
const keep = (d) => { try { if (agentOn()) sessionStorage.setItem(DRAFT, JSON.stringify(d)); } catch { /* the typing is still on the screen */ } };
const KEY = { vat_mode: (p) => (p.vat_mode === "exempt" ? "exempt" : "add"), diagnosis_enabled: (p) => (p.diagnosis_enabled === false ? "off" : "on"), notifications: (p) => (p.notifications === true ? "yes" : p.notifications === false ? "no" : "") };
const savedValue = (k) => (KEY[k] ? KEY[k](saved) : saved[k] ?? "");
form.addEventListener("input", (ev) => { const k = ev.target.name; keep({ ...draft(), [k]: [ev.target.value, savedValue(k)] }); });
function fill(p) {
  saved = p;
  const d = draft(), replaced = [];
  for (const k of [...fields.map((i) => i.name).filter((n) => n !== "notifications"), "vat_mode", "diagnosis_enabled", "notifications"]) {
    let v = savedValue(k);
    if (d[k]) { if (d[k][1] === v) v = d[k][0]; else { if (d[k][0] !== v) replaced.push(`${d[k][0]}`); delete d[k]; } }
    const inputs = form.elements[k];
    if (inputs instanceof RadioNodeList) { for (const r of inputs) r.checked = r.value === v; } else inputs.value = v;
  }
  keep(d);
  showDevice(yes.checked);
  for (const [, dst] of MIRROR) if (dst.value) dst.dataset.own = "1"; // a contact that was saved is the owner's choice
  if (replaced.length) announce(`הפרטים עודכנו. מה שהוקלד כאן ולא נשמר הוחלף: ${replaced.join(", ")}`);
}

// the server's list of what the profile still lacks (services/missing.py): at most two, each goes to its field
function gaps(list) {
  const at = { full_name: "full_name", business_name: "business_name", owner_phone: "phone", owner_email: "owner_email" };
  $("#gaps").replaceChildren(...(list.length ? [el("div", { class: "gaps", role: "group", "aria-labelledby": "gaps-h" }, el("h2", { id: "gaps-h" }, "חסר להמשך"),
    ...list.slice(0, 2).map((i) => { const b = el("button", { type: "button", class: "btn secondary" }, i.label); b.addEventListener("click", () => $("#" + at[i["key"]]).focus()); return b; }))] : []));
}

async function load() {
  const box = $("#content"), hadFocus = box.contains(document.activeElement); // a retry button was just pressed
  clearAnnounce();
  form.hidden = true;
  box.replaceChildren(stateBox("loading", "טוענים…"));
  try {
    const p = await api("/profile");
    fill(p);
    gaps(p.missing || []);
  } catch (e) {
    if (e.status === 401) return;
    if (e.status !== 404) { box.replaceChildren(stateBox(e.retry ? "offline" : "error", e.message, load)); if (hadFocus) focusHeading(); return; }
    first = true; // no profile yet
    fill({});
  }
  if (!aMail.value) { // the sign-in address as a start; what they type (also as their own e-mail) replaces it
    const d = await api("/profile/defaults").catch(() => null);
    if (d?.email && !aMail.value) aMail.value = aMail.dataset.start = d.email;
  }
  box.replaceChildren();
  form.hidden = false;
  if (first) announce("ברוכים הבאים. מלאו את השם כדי להמשיך.");
  if (hadFocus) focusHeading();
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (busy) return;
  clearAnnounce();
  const errors = validate({ full_name: name.value, business_name: biz.value, phone: phone.value, owner_email: ownerMail.value, website: website.value, a11y_contact_name: aName.value, a11y_contact_phone: aPhone.value, a11y_contact_email: aMail.value }).map(([k, message]) => ({ input: $("#" + k), message }));
  showErrors(fields, errors);
  if (errors.length) return;
  busy = true; $("#submit").setAttribute("aria-disabled", "true");
  const wanted = yes.checked, asked = wanted ? askDevice() : null; // the browser asks only inside the press
  try {
    await api("/profile", { method: "PUT", body: { full_name: name.value.trim(), business_name: biz.value.trim() || null, phone: phone.value.trim() || null, owner_email: ownerMail.value.trim() || null, website: normUrl(website.value), a11y_contact_name: aName.value.trim(), a11y_contact_phone: aPhone.value.trim(), a11y_contact_email: aMail.value.trim(), vat_mode: $("#vat_exempt").checked ? "exempt" : "add", diagnosis_enabled: !$("#diag_off").checked, notifications: wanted } });
    if (!wanted) notifyOff();
    showDevice(wanted);
    if (wanted && (await asked) === "granted") { await device.ready; await device.enable(asked); }
    if (first) { location.replace("/pages/home.html"); return; }
    keep({});
    website.value = normUrl(website.value) ?? ""; // shown as it was saved ("example.co.il" -> "https://example.co.il")
    announce("✓ הפרטים נשמרו");
  } catch (e) {
    if (e.status === 401) return;
    announce(e.message, { error: true });
    if (e.refetch) { keep({}); load(); } // 409: show what the server has now
  } finally { busy = false; $("#submit").removeAttribute("aria-disabled"); }
});
