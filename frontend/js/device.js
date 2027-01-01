// What this phone remembers: which side of the app was chosen, and the jobs the customer saved (an app token each).
// localStorage of our own origin only; a token is sent as X-Portal-Token and is never put in an address, a log or a cache.
import { ApiError, MSG, readJson, send } from "./api.js";

const ROLE = "ms.role", JOBS = "ms.jobs";
export const GONE = "העבודה הזו כבר לא זמינה, בקשו קישור חדש.";
export const read = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
export const write = (k, v) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); return true; } catch { return false; } };
export const role = () => read(ROLE);
export const setRole = (r) => write(ROLE, r);
export function jobs() {
  try { const l = JSON.parse(read(JOBS)); return Array.isArray(l) ? l.filter((j) => j && typeof j.id === "string" && /^[A-Za-z0-9_-]{43}$/.test(j.token)) : []; } catch { return []; }
}
export const forget = (id) => write(JOBS, JSON.stringify(jobs().filter((j) => j.id !== id)));

// gone: OUR server said this token opens nothing. A 404 from anything else (a server being replaced) never deletes a saved job.
export async function portalCall(token, path, method = "GET", body) {
  const res = await send(window.MS_CONFIG.apiBase + path, { method, body, headers: { "X-Portal-Token": token } });
  const data = await readJson(res);
  if (res.ok) return data;
  const e = data && data.error;
  throw new ApiError(res.status, (e && e.code) || "http_error", (e && typeof e.message === "string" && e.message) || MSG.generic,
    { gone: res.status === 404 && e?.code === "not_found" });
}

// a live link token -> this phone's own token for the job; saving the same job again replaces the earlier one
export async function saveJob(linkToken) {
  const made = await portalCall(linkToken, "/portal/app", "POST");
  const before = jobs(), old = before.filter((j) => j.job === made.job);
  const drop = (token) => portalCall(token, "/portal/app/remove", "POST").catch(() => {});
  if (!write(JOBS, JSON.stringify([...before.filter((j) => j.job !== made.job), { id: made.id, job: made.job, token: made.token }]))) {
    await drop(made.token);
    throw new ApiError(0, "storage", "הדפדפן לא מאפשר לשמור בטלפון. ייתכן שזו גלישה פרטית.");
  }
  old.forEach((j) => drop(j.token));
  return made;
}
