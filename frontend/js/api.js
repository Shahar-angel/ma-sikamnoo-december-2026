// API client. Base URL comes from /config.js (window.MS_CONFIG). Hebrew texts come from the server's error.message.
// Nothing here writes to the DOM, and nothing logs a token, a body or a response.
import { accessToken, refresh, goLogin } from "./auth.js";

export class ApiError extends Error {
  constructor(status, code, message, extra = {}) { super(message); Object.assign(this, { status, code }, extra); }
}

export const MSG = {
  offline: "אין חיבור לרשת. בדקו את החיבור ונסו שוב.",
  slow: "השרת מגיב לאט מדי. נסו שוב.",
  conflict: "הבקשה עודכנה, רעננו",
  generic: "משהו השתבש. נסו שוב.",
};

// fetch with a timeout; a network failure or a timeout becomes an ApiError with retry:true.
export async function send(url, { method = "GET", headers = {}, body, timeout = 15000 } = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  try {
    return await fetch(url, { method, headers: { Accept: "application/json", ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...headers },
      body: body === undefined ? undefined : JSON.stringify(body), signal: ctl.signal, credentials: "omit", cache: "no-store" });
  } catch (e) {
    throw new ApiError(0, e.name === "AbortError" ? "timeout" : "offline", e.name === "AbortError" ? MSG.slow : MSG.offline, { retry: true });
  } finally { clearTimeout(timer); }
}

export async function readJson(res) {
  if (res.status === 204) return null;
  try { return await res.json(); } catch { return null; }
}

export async function api(path, { method = "GET", body, timeout } = {}) {
  const base = window.MS_CONFIG.apiBase;
  for (let attempt = 0; ; attempt++) {
    const token = await accessToken(); // refreshes first when close to expiry
    if (!token) { goLogin(); throw new ApiError(401, "unauthorized", "נדרשת התחברות מחדש"); }
    const res = await send(base + path, { method, body, timeout, headers: { Authorization: `Bearer ${token}` } });
    if (res.status === 401) {
      if (attempt === 0 && (await refresh())) continue; // one refresh, one retry
      goLogin();
      throw new ApiError(401, "unauthorized", "נדרשת התחברות מחדש");
    }
    const data = await readJson(res);
    if (res.ok) return data;
    const e = data && data.error;
    if (res.status === 409) throw new ApiError(409, (e && e.code) || "conflict", MSG.conflict, { refetch: true });
    throw new ApiError(res.status, (e && e.code) || "http_error", (e && typeof e.message === "string" && e.message) || MSG.generic);
  }
}
