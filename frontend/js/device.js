// What this phone remembers: which side of the app was chosen, and the jobs the customer saved (an app token each).
// localStorage of our own origin only; a token is sent as X-Portal-Token and is never put in an address, a log or a cache.
import { ApiError, MSG, readJson, send } from "./api.js";

const ROLE = "ms.role", JOBS = "ms.jobs", MEMBERS = "ms.members", REMOVED = "ms.removed";
export const GONE = "העבודה הזו כבר לא זמינה, בקשו קישור חדש.";
export const read = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
export const write = (k, v) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); return true; } catch { return false; } };
export const role = () => read(ROLE);
export const setRole = (r) => write(ROLE, r);
const list = (key) => { try { const l = JSON.parse(read(key)); return Array.isArray(l) ? l : []; } catch { return []; } };
const saved = (key) => list(key).filter((j) => j && typeof j.id === "string" && /^[A-Za-z0-9_-]{43}$/.test(j.token));
const put = (key, l) => write(key, JSON.stringify(l));
export const jobs = () => saved(JOBS);
export const members = () => saved(MEMBERS); // the professionals whose app this phone joined
const removed = () => list(REMOVED).filter((x) => typeof x === "string"); // jobs the customer removed: sync does not bring them back
export const forget = (id) => put(JOBS, jobs().filter((j) => j.id !== id));
export function removeJob(id) {
  const j = jobs().find((x) => x.id === id);
  if (j) put(REMOVED, [...removed().filter((x) => x !== j.job), j.job].slice(-100));
  forget(id);
}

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
  if (!put(JOBS, [...before.filter((j) => j.job !== made.job), { id: made.id, job: made.job, token: made.token, ...(old[0]?.member ? { member: old[0].member } : {}) }])) {
    await drop(made.token);
    throw new ApiError(0, "storage", NO_STORAGE);
  }
  put(REMOVED, removed().filter((x) => x !== made.job)); // added again by hand
  old.forEach((j) => drop(j.token));
  return made;
}

// ---- a joined phone (docs/CUSTOMER_SYNC.md) ----
const NO_STORAGE = "הדפדפן לא מאפשר לשמור בטלפון. ייתכן שזו גלישה פרטית.";
const end = (token, path) => portalCall(token, path, "POST").catch(() => {});

// the press on join.html. Joining the same customer again replaces the earlier joining on this phone.
export async function join(invite) {
  const made = await portalCall(invite, "/portal/join", "POST");
  const before = members(), mine = before.filter((m) => m.customer === made.customer);
  const entry = { id: made.id, token: made.token, customer: made.customer, business: made.business };
  if (!put(MEMBERS, [...before.filter((m) => m.customer !== made.customer), entry])) {
    await end(made.token, "/portal/leave");
    throw new ApiError(0, "storage", NO_STORAGE);
  }
  put(JOBS, jobs().filter((j) => !mine.some((m) => m.id === j.member))); // they come back with the new joining
  await Promise.all(mine.map((m) => end(m.token, "/portal/leave")));
  return entry;
}

// One at a time across tabs, so two never ask for the same job. Never throws: added are the tokens of the new jobs, failed the first network error.
export const sync = () => (navigator.locks ? navigator.locks.request("ms.sync", syncNow) : syncNow());
async function syncNow() {
  const added = [];
  let failed = null;
  for (const m of members()) {
    let r;
    try { r = await portalCall(m.token, "/portal/sync", "POST", { jobs: [...new Set([...jobs().map((j) => j.job), ...removed()])].slice(0, 100) }); }
    catch (e) { if (e.gone) put(MEMBERS, members().filter((x) => x.id !== m.id)); else failed = e; continue; } // disconnected: its tokens are dead and leave by themselves
    const out = removed(), fresh = r.jobs.filter((n) => !out.includes(n.job)).map((n) => ({ id: n.id, job: n.job, token: n.token, member: m.id }));
    r.jobs.filter((n) => out.includes(n.job)).forEach((n) => end(n.token, "/portal/app/remove"));
    const kept = jobs().filter((j) => !(j.member === m.id && r.gone.includes(j.job)) && !fresh.some((n) => n.job === j.job))
      .map((j) => (r.mine.includes(j.job) ? { ...j, member: m.id } : j));
    if (put(JOBS, [...kept, ...fresh])) added.push(...fresh.map((n) => n.token));
  }
  return { added, failed };
}

// "יציאה מהאפליקציה": the joining and its jobs leave the phone, and end on the server
export async function leave(m) {
  try { await portalCall(m.token, "/portal/leave", "POST"); } catch (e) { if (!e.gone) throw e; }
  for (const j of jobs().filter((x) => x.member === m.id)) { await end(j.token, "/portal/app/remove"); forget(j.id); }
  put(MEMBERS, members().filter((x) => x.id !== m.id));
}
