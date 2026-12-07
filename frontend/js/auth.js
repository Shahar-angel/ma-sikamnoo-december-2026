// Supabase Auth over its REST API (no supabase-js). Uses only the publishable key.
// Storage trade-off: the session lives in sessionStorage. It dies with the tab (so a shared computer does not keep a login),
// but any script on this origin could read it; the CSP (script-src 'self') and the text-only DOM rule are what protect it.
// localStorage would survive a restart, which is worse for the same XSS risk. The password is never stored. Tokens are never logged.
import { ApiError, MSG, readJson, send } from "./api.js";

const KEY = "ms.session";
const SKEW = 60; // seconds: refresh this long before expiry
const cfg = () => window.MS_CONFIG;
const now = () => Math.floor(Date.now() / 1000);

const load = () => { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; } };
const save = (s) => sessionStorage.setItem(KEY, JSON.stringify(s));
export const clearSession = () => sessionStorage.removeItem(KEY);
export const hasSession = () => !!load()?.refresh_token;
export const sessionEmail = () => load()?.email || "";

const AUTH_MSG = {
  invalid_credentials: "האימייל או הסיסמה שגויים",
  user_already_exists: "כבר קיים חשבון עם האימייל הזה. אפשר להיכנס במקום להירשם",
  email_exists: "כבר קיים חשבון עם האימייל הזה. אפשר להיכנס במקום להירשם",
  weak_password: "הסיסמה חלשה מדי. בחרו סיסמה ארוכה יותר, עם אותיות ומספרים",
  email_not_confirmed: "האימייל עדיין לא אושר. בדקו את תיבת הדואר ולחצו על הקישור",
  over_email_send_rate_limit: "נשלחו יותר מדי הודעות. נסו שוב בעוד כמה דקות",
  over_request_rate_limit: "יותר מדי ניסיונות. נסו שוב בעוד כמה דקות",
  email_address_invalid: "כתובת האימייל אינה תקינה",
  signup_disabled: "ההרשמה סגורה כרגע",
  same_password: "הסיסמה החדשה זהה לישנה. בחרו סיסמה אחרת",
  bad_jwt: "הקישור פג תוקף או כבר נוצל. אפשר לבקש קישור חדש",
  no_authorization: "הקישור פג תוקף או כבר נוצל. אפשר לבקש קישור חדש",
};

async function call(path, { method = "POST", body, token, query = "" } = {}) {
  const headers = { apikey: cfg().supabasePublishableKey, ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  const res = await send(`${cfg().supabaseUrl}/auth/v1/${path}${query}`, { method, headers, body });
  const data = await readJson(res);
  if (!res.ok) {
    const code = (data && (data.error_code || data.code)) || "";
    throw new ApiError(res.status, String(code), AUTH_MSG[code] || (res.status === 429 ? AUTH_MSG.over_request_rate_limit : MSG.generic));
  }
  return data;
}

function store(d, email) {
  save({ access_token: d.access_token, refresh_token: d.refresh_token, expires_at: d.expires_at || now() + (d.expires_in || 3600), email: email || (d.user && d.user.email) || load()?.email || "" });
}

export async function signIn(email, password) {
  store(await call("token", { query: "?grant_type=password", body: { email, password } }), email);
}

// -> "signed-in" when the project signs people in at once, "confirm" when an e-mail must be confirmed first.
export async function signUp(email, password) {
  const d = await call("signup", { body: { email, password } });
  if (d && d.access_token) { store(d, email); return "signed-in"; }
  return "confirm";
}

// The recovery link's session sets the new password. The token is used once and never stored.
export const setPassword = (token, password) => call("user", { method: "PUT", token, body: { password } }).then(() => undefined);

export const recover = (email) => call("recover", { body: { email } }).then(() => undefined);

let inflight = null;
// -> true when a fresh session was stored. false: the refresh token is no longer valid (session cleared).
// Network trouble throws and keeps the session, so a flaky connection does not log anyone out.
export function refresh() {
  inflight ||= (async () => {
    const s = load();
    if (!s?.refresh_token) return false;
    try { store(await call("token", { query: "?grant_type=refresh_token", body: { refresh_token: s.refresh_token } })); return true; }
    catch (e) { if (e.retry) throw e; clearSession(); return false; }
  })().finally(() => { inflight = null; });
  return inflight;
}

export async function accessToken() {
  const s = load();
  if (!s) return null;
  if (s.expires_at - now() < SKEW && !(await refresh())) return null;
  return load()?.access_token || null;
}

export async function signOut() {
  let s = load();
  try { // best effort: an expired access token is refreshed first, so the server-side logout is not rejected
    if (s?.refresh_token && s.expires_at - now() < SKEW) { await refresh(); s = load(); }
    if (s?.access_token) await call("logout", { token: s.access_token, query: "?scope=local" });
  } catch { /* offline or already invalid: the token expires by itself */ }
  clearSession(); // always, whatever happened above
}

const PAGES = { home: "/pages/home.html", profile: "/pages/profile.html", customers: "/pages/customers.html", appointments: "/pages/appointments.html" }; // pages that need no query
export const goLogin = (next = (location.pathname.match(/(\w+)\.html$/) || [])[1]) => location.replace("/pages/login.html" + (PAGES[next] ? `?next=${next}` : ""));
export const nextUrl = () => PAGES[new URLSearchParams(location.search).get("next")] || null; // whitelist: no open redirect

// Guard for signed-in pages. Returns false after starting a redirect.
export function requireSession(name) { if (hasSession()) return true; goLogin(name); return false; }
