// login.html and forgot.html (there is no public signup: professionals are invited, and the invitation e-mail lands on login.html like a password reset): one small module, chosen by <body data-page>.
import { recover, setPassword, signIn, nextUrl } from "./auth.js";
import { $, announce, clearAnnounce, showErrors } from "./dom.js";

const page = document.body.dataset.page;
const form = $("#form"), email = $("#email"), password = $("#password"), submit = $("#submit");
const inputs = [email, password].filter(Boolean);
const EMAIL_RE = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;
let busy = false;

// ---- the return from an e-mail link (login page only). Supabase puts a session in the address: #access_token=... (or #error=...), or ?code=...
// Everything sensitive is read first and removed from the address at once; the recovery token lives in this variable only (never stored, never logged).
let recoveryToken = null;
if (page === "login") {
  const h = new URLSearchParams(location.hash.slice(1)), s = new URLSearchParams(location.search);
  const arrived = location.hash.length > 1 || s.has("code") || s.has("error") || s.has("error_code");
  if (arrived) {
    const keep = s.get("next") ? "?" + new URLSearchParams({ next: s.get("next") }) : ""; // not sensitive, and the redirect after login needs it
    const failed = h.get("error_code") || h.get("error") || s.get("error_code") || s.get("error"), token = h.get("access_token"), type = h.get("type");
    history.replaceState(null, "", location.pathname + keep);
    if (failed) announce("הקישור פג תוקף או כבר נוצל. אפשר לבקש קישור חדש דרך \"שכחתי סיסמה\".", { error: true });
    else if (token && (type === "recovery" || type === "invite")) { recoveryToken = token; showReset(type === "invite"); }
    else announce("✓ האימייל אושר, אפשר להיכנס.");
  }
}

function showReset(invited = false) {
  $("#form").hidden = true; $("#links").hidden = true; $("#invite-only").hidden = true; $("#reset").hidden = false;
  const title = invited ? "ברוכים הבאים: בחרו סיסמה" : "בחרו סיסמה חדשה";
  $("#h1").textContent = title; document.title = `${title} – מה סיכמנו`;
  $("#newpw").focus();
}

$("#reset")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (busy) return;
  clearAnnounce();
  const a = $("#newpw"), b = $("#newpw2"), errors = [];
  if (!a.value) errors.push({ input: a, message: "יש להזין סיסמה" });
  else if (a.value.length < 8) errors.push({ input: a, message: "הסיסמה צריכה להיות לפחות 8 תווים" });
  if (a.value && b.value !== a.value) errors.push({ input: b, message: "הסיסמאות אינן זהות" });
  showErrors([a, b], errors);
  if (errors.length) return;
  busy = true; $("#reset-go").setAttribute("aria-disabled", "true");
  try {
    await setPassword(recoveryToken, a.value);
    recoveryToken = null; a.value = ""; b.value = "";
    $("#reset").hidden = true; $("#form").hidden = false; $("#links").hidden = false; $("#invite-only").hidden = false;
    $("#h1").textContent = "כניסה"; document.title = "כניסה – מה סיכמנו";
    announce("✓ הסיסמה עודכנה. אפשר להיכנס עם הסיסמה החדשה."); email.focus();
  } catch (e) {
    if (e.code === "same_password" || e.code === "weak_password") showErrors([a, b], [{ input: a, message: e.message }]);
    else {
      announce(e.message, { error: true });
      if (!e.retry) { recoveryToken = null; $("#reset").hidden = true; $("#form").hidden = false; $("#links").hidden = false; $("#invite-only").hidden = false; $("#h1").textContent = "כניסה"; } // an expired link cannot be retried
    }
  } finally { busy = false; $("#reset-go").removeAttribute("aria-disabled"); }
});

function validate(values) {
  const errors = [];
  if (!values.email.trim()) errors.push(["email", "יש להזין אימייל"]);
  else if (!EMAIL_RE.test(values.email.trim())) errors.push(["email", "כתובת האימייל אינה תקינה. למשל: name@example.com"]);
  if (values.password !== undefined) {
    if (!values.password) errors.push(["password", "יש להזין סיסמה"]);
  }
  return errors;
}

form?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (busy) return;
  clearAnnounce();
  const by = { email, password };
  const errors = validate({ email: email.value, password: password?.value }).map(([k, message]) => ({ input: by[k], message }));
  showErrors(inputs, errors);
  if (errors.length) return;
  busy = true;
  submit.setAttribute("aria-disabled", "true");
  announce(page === "login" ? "מתבצעת כניסה…" : "שולחים…");
  try {
    const mail = email.value.trim();
    if (page === "login") { await signIn(mail, password.value); location.replace(nextUrl() || "/pages/home.html"); return; }
    if (page === "forgot") {
      await recover(mail);
      announce("✓ אם קיים חשבון עם האימייל הזה, נשלח אליו קישור לאיפוס הסיסמה.");
    }
  } catch (e) {
    const target = e.retry ? null : page === "login" && e.code === "invalid_credentials" ? password : e.code?.includes("email") ? email : null;
    if (target) showErrors(inputs, [{ input: target, message: e.message }]); else announce(e.message, { error: true });
    if (page === "login" && target === password) password.select();
  } finally { busy = false; submit.removeAttribute("aria-disabled"); }
});
