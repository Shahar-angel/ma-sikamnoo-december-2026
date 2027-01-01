// Shared page helpers: guard, formatting (display only: every amount arrives from the server as a string and is shown as it is), Israel-time days.
import { goLogin, requireSession, signOut } from "./auth.js";
import { $, el, focusHeading, stateBox } from "./dom.js";
import { initMenu } from "./menu.js";
import { VISIT_KIND, grp, rate } from "./messages.js";
import { termsGate } from "./terms.js";

export function boot(name) {
  if (!requireSession(name)) return false;
  initMenu();
  $("#signout").addEventListener("click", async () => { await signOut(); goLogin(); });
  focusIfNavigated();
  termsGate((location.pathname.match(/(\w+)\.html$/) || [])[1]); // before first use: the terms and privacy notice (redirects when not yet accepted)
  agentBoot();
  return true;
}

// The voice agent on a signed-in screen. Shown above the agent's bar (agentbar.js), links to public pages leave the frame, which only holds signed-in ones.
export function agentBoot() {
  if (window.self !== window.top) { // shown above the agent's bar (agentbar.js): links to public pages leave the frame, which only holds signed-in ones
    document.body.classList.add("framed");
    for (const a of document.querySelectorAll(".site-footer a")) a.target = "_top";
  } else if (window.MS_CONFIG.live) import("./agentbar.js").then((m) => m.mountBar()).catch(() => {});
}

// Loading state, then fn() fills the box. A failure shows the error state with a retry; 401 is already redirecting.
// arrived by voice navigation (agent.js sets the flag): focus on the heading
export function focusIfNavigated() { try { if (sessionStorage.getItem("ms.nav")) { sessionStorage.removeItem("ms.nav"); focusHeading(); } } catch { /* ignore */ } }

export async function guard(box, fn) {
  const had = box.contains(document.activeElement); // a retry button was just pressed
  box.replaceChildren(stateBox("loading", "טוענים…"));
  try { await fn(); } catch (e) {
    if (e.status === 401) return;
    box.replaceChildren(stateBox(e.retry ? "offline" : "error", e.message || "משהו השתבש. נסו שוב.", () => guard(box, fn)));
  }
  if (had) focusHeading();
}

export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const bdi = (s) => el("bdi", {}, s);
export const newWindow = () => el("span", { class: "sr-only" }, " (נפתח בחלון חדש)"); // for a link with target=_blank: said to a screen reader
// A status chip: a shape and words, never colour alone. kind: act (the professional must act) | ok (the customer answered) | hold (waiting for the customer)
const SHAPE = { act: "▲", ok: "✓", hold: "◷" };
export const stateTag = (kind, text) => el("span", { class: `st st-${kind}` }, el("span", { "aria-hidden": "true" }, SHAPE[kind]), text);
export { grp, rate };
export const money = (v) => bdi(`₪${grp(v)}`);
// A quick button and, beside it, the small microphone: "talk to the agent about this one" (agentbar.js listens for agent:open; only the known ids are sent).
const svg = (tag, attrs) => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };
const micIcon = () => { const s = svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" }); s.append(svg("rect", { x: 9, y: 3, width: 6, height: 11, rx: 3 }), svg("path", { d: "M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" })); return s; };
export function agentMic(ids, name) {
  const b = el("button", { type: "button", class: "mic-agent noprint", "aria-label": `לדבר עם הסוכן על ${name}` });
  b.append(micIcon());
  b.addEventListener("click", () => document.dispatchEvent(new CustomEvent("agent:open", { detail: Object.fromEntries(Object.entries(ids).filter(([, v]) => v)) })));
  return b;
}
export const withMic = (button, ids, name) => el("div", { class: "with-mic" }, button, agentMic(ids, name));
export const row = (label, value, cls = "") => el("li", { class: `rrow ${cls}`.trim() }, el("span", {}, label), value instanceof Node ? value : el("span", {}, value));

// how long a visit takes, in words
export const lasts = (min) => (min === 60 ? "שעה" : min === 90 ? "שעה וחצי" : min === 120 ? "שעתיים" : min % 60 === 0 ? `${min / 60} שעות` : `${min} דקות`);

// ---- Israel time ----
export const TZ = "Asia/Jerusalem";
const dtf = new Intl.DateTimeFormat("he-IL", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const df = new Intl.DateTimeFormat("he-IL", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric" });
const tf = new Intl.DateTimeFormat("he-IL", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const fmtDT = (iso) => dtf.format(new Date(iso)).replace(",", "");
export const fmtD = (iso) => df.format(new Date(iso));
export const fmtT = (iso) => tf.format(new Date(iso));

const part = (d, type, opts) => new Intl.DateTimeFormat("en-US", { timeZone: TZ, ...opts }).formatToParts(d).find((p) => p.type === type).value;
// The Israeli calendar date of an instant.
export function ilDate(d = new Date()) { return { y: +part(d, "year", { year: "numeric" }), m: +part(d, "month", { month: "numeric" }), d: +part(d, "day", { day: "numeric" }) }; }
// 00:00 of a calendar day in Israel, as an ISO string with its offset (calendar arithmetic in UTC, so a clock change cannot shift the date).
export function dayStart(y, m, d) {
  const midnight = new Date(Date.UTC(y, m - 1, d, -3)); // the offset AT that midnight (the clock changes at 02:00, so noon would be an hour off on that day)
  const off = part(midnight, "timeZoneName", { timeZoneName: "longOffset" }).replace("GMT", "") || "+00:00";
  const c = new Date(Date.UTC(y, m - 1, d));
  return `${c.getUTCFullYear()}-${String(c.getUTCMonth() + 1).padStart(2, "0")}-${String(c.getUTCDate()).padStart(2, "0")}T00:00:00${off}`;
}
export const q = (params) => new URLSearchParams(params).toString();

export const WO_STATUS = { draft: "טיוטה", open: "פתוחה", awaiting_customer_approval: "ממתינה לאישור הלקוח", awaiting_action: "ממתינה לפעולה", in_progress: "בביצוע", completed: "הושלמה", closed: "נסגרה" };
export const APPT_STATUS = { proposed: "ממתינה לאישור הלקוח", confirmed: "מאושרת", declined: "הלקוח דחה", change_requested: "הלקוח ביקש מועד אחר", cancelled: "בוטלה" };
export const APPT_KIND = VISIT_KIND;

// A wall-clock time in Israel (as typed into a datetime-local box, which the browser would read in ITS zone) -> a UTC ISO string. The offset is the one at noon of that day.
export function ilInstant(y, m, d, h, mi) {
  const off = dayStart(y, m, d).slice(-6);
  return new Date(`${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}T${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}:00${off}`).toISOString();
}

// Keeps a page current while it stays open: when the tab comes back to the front, when the page is restored from the back/forward cache, and about every 45 seconds.
// It does nothing while a sheet is open or a field is being typed in; fn(true) should re-draw only when something changed.
export function liveRefresh(fn, every = 45000) {
  let busy = false;
  const run = async () => {
    if (busy || document.visibilityState !== "visible" || document.querySelector("dialog[open]") || document.activeElement?.matches?.("input, textarea, select")) return;
    busy = true;
    try { await fn(true); } catch { /* a missed refresh is fine: the next one tries again */ } finally { busy = false; }
  };
  document.addEventListener("visibilitychange", run);
  addEventListener("pageshow", (e) => { if (e.persisted) run(); });
  setInterval(run, every);
}
