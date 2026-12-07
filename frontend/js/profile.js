// profile.html: full name, business name, phone. GET and PUT /profile. First login = no profile yet (404): empty form, then home.
import { goLogin, requireSession, signOut } from "./auth.js";
import { focusIfNavigated } from "./ui.js";
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading, openSheet, showErrors, stateBox } from "./dom.js";
import { micIcon, NOTE, profileFlow, talk } from "./agent.js";

const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/; // same rule as the server
const form = $("#form"), fields = ["full_name", "business_name", "phone"].map((id) => $("#" + id)), [name, biz, phone] = fields;
let first = false, busy = false;

function validate(v) {
  const e = [];
  const n = v.full_name.trim(), b = v.business_name.trim(), p = v.phone.trim();
  if (!n) e.push(["full_name", "יש להזין שם מלא"]);
  else if (n.length > 120) e.push(["full_name", "השם ארוך מדי. עד 120 תווים"]);
  if (b.length > 120) e.push(["business_name", "שם העסק ארוך מדי. עד 120 תווים"]);
  if (p && !PHONE_RE.test(p)) e.push(["phone", "מספר הטלפון אינו תקין. ספרות, רווחים ומקף, ו-+ בתחילה. למשל 050-1234567"]);
  return e;
}

if (requireSession("profile")) {
  focusIfNavigated();
  $("#signout").addEventListener("click", async () => { await signOut(); goLogin(); });
  $("#why").addEventListener("click", (ev) => openSheet("למה מבקשים את הפרטים", el("p", {}, "השם והטלפון מופיעים ללקוחות שלכם כשהם מקבלים הצעה או חשבון. את שם העסק אפשר להשאיר ריק."), ev.currentTarget));
  const voice = $("#voice");
  voice.prepend(micIcon());
  voice.addEventListener("click", () => {
    const show = () => { $("#talk").replaceChildren(); form.hidden = false; voice.hidden = false; voice.focus(); };
    form.hidden = true; voice.hidden = true;
    const back = () => { const b = el("button", { type: "button", class: "link", id: "back" }, "חזרה להקלדה"); b.addEventListener("click", show); return b; };
    talk($("#talk"), profileFlow({ back, saved: async () => { await load(); announce("✓ הפרטים נשמרו"); } }), { note: NOTE });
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
    $(p.vat_mode === "exempt" ? "#vat_exempt" : "#vat_add").checked = true;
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
  const errors = validate({ full_name: name.value, business_name: biz.value, phone: phone.value }).map(([k, message]) => ({ input: $("#" + k), message }));
  showErrors(fields, errors);
  if (errors.length) return;
  busy = true; $("#submit").setAttribute("aria-disabled", "true");
  try {
    await api("/profile", { method: "PUT", body: { full_name: name.value.trim(), business_name: biz.value.trim() || null, phone: phone.value.trim() || null, vat_mode: $("#vat_exempt").checked ? "exempt" : "add" } });
    if (first) { location.replace("/pages/home.html"); return; }
    announce("✓ הפרטים נשמרו");
  } catch (e) {
    if (e.status === 401) return;
    announce(e.message, { error: true });
    if (e.refetch) load(); // 409: show what the server has now
  } finally { busy = false; $("#submit").removeAttribute("aria-disabled"); }
});
