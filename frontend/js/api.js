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

// how many requests are running: a screen is not drawn again under one (ui.js quiet)
let running = 0;
export const inFlight = () => running > 0;

// fetch with a timeout; a network failure or a timeout becomes an ApiError with retry:true.
export async function send(url, { method = "GET", headers = {}, body, timeout = 15000, keepalive = false } = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  running++;
  try {
    const form = body instanceof FormData; // an upload: the browser sets the multipart type and boundary
    return await fetch(url, { method, headers: { Accept: "application/json", ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}), ...headers },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body), signal: ctl.signal, credentials: "omit", cache: "no-store", keepalive });
  } catch (e) {
    throw new ApiError(0, e.name === "AbortError" ? "timeout" : "offline", e.name === "AbortError" ? MSG.slow : MSG.offline, { retry: true });
  } finally { clearTimeout(timer); running--; }
}

export async function readJson(res) {
  if (res.status === 204) return null;
  try { return await res.json(); } catch { return null; }
}

export async function api(path, { method = "GET", body, timeout, keepalive } = {}) {
  const base = window.MS_CONFIG.apiBase;
  for (let attempt = 0; ; attempt++) {
    const token = await accessToken(); // refreshes first when close to expiry
    if (!token) { goLogin(); throw new ApiError(401, "unauthorized", "נדרשת התחברות מחדש"); }
    const res = await send(base + path, { method, body, timeout, keepalive, headers: { Authorization: `Bearer ${token}` } });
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

// A file (the calendar .ics) needs the Authorization header, so a plain link cannot fetch it: fetch, then save the bytes through a temporary link.
export async function download(path, filename, accept) {
  const token = await accessToken();
  if (!token) { goLogin(); throw new ApiError(401, "unauthorized", "נדרשת התחברות מחדש"); }
  const res = await send(window.MS_CONFIG.apiBase + path, { headers: { Authorization: `Bearer ${token}`, Accept: accept } });
  if (res.status === 401) { goLogin(); throw new ApiError(401, "unauthorized", "נדרשת התחברות מחדש"); }
  if (!res.ok) throw new ApiError(res.status, "http_error", MSG.generic);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.hidden = true;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
