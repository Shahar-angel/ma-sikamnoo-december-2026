// login.html, signup.html and forgot.html: one small module, chosen by <body data-page>.
import { recover, signIn, signUp, nextUrl } from "./auth.js";
import { $, announce, clearAnnounce, showErrors } from "./dom.js";

const page = document.body.dataset.page;
const form = $("#form"), email = $("#email"), password = $("#password"), submit = $("#submit");
const inputs = [email, password].filter(Boolean);
const EMAIL_RE = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;
let busy = false;

function validate(values) {
  const errors = [];
  if (!values.email.trim()) errors.push(["email", "יש להזין אימייל"]);
  else if (!EMAIL_RE.test(values.email.trim())) errors.push(["email", "כתובת האימייל אינה תקינה. למשל: name@example.com"]);
  if (values.password !== undefined) {
    if (!values.password) errors.push(["password", "יש להזין סיסמה"]);
    else if (page === "signup" && values.password.length < 8) errors.push(["password", "הסיסמה צריכה להיות לפחות 8 תווים"]);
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
  announce(page === "login" ? "מתבצעת כניסה…" : page === "signup" ? "מתבצעת הרשמה…" : "שולחים…");
  try {
    const mail = email.value.trim();
    if (page === "login") { await signIn(mail, password.value); location.replace(nextUrl() || "/pages/home.html"); return; }
    if (page === "signup") {
      if ((await signUp(mail, password.value)) === "signed-in") { location.replace("/pages/profile.html"); return; }
      password.value = "";
      announce("✓ שלחנו אליכם הודעה לאישור האימייל. אחרי האישור אפשר להיכנס.");
    } else {
      await recover(mail);
      announce("✓ אם קיים חשבון עם האימייל הזה, נשלח אליו קישור לאיפוס הסיסמה.");
    }
  } catch (e) {
    const target = e.retry ? null : page === "login" && e.code === "invalid_credentials" ? password : e.code?.includes("email") || e.code === "user_already_exists" ? email : page === "signup" && e.code === "weak_password" ? password : null;
    if (target) showErrors(inputs, [{ input: target, message: e.message }]); else announce(e.message, { error: true });
    if (page === "login" && target === password) password.select();
  } finally { busy = false; submit.removeAttribute("aria-disabled"); }
});
