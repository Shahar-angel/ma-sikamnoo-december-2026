// Shared page helpers: guard, formatting (display only: every amount arrives from the server as a string and is shown as it is), Israel-time days.
import { goLogin, requireSession, signOut } from "./auth.js";
import { $, announce, el, focusHeading, stateBox } from "./dom.js";
import { inFlight } from "./api.js";
import { initMenu } from "./menu.js";
import { VISIT_KIND, grp, rate } from "./messages.js";
import { termsGate } from "./terms.js";

export function boot(name) {
  if (!requireSession(name)) return false;
  initMenu();
  $("#signout").addEventListener("click", async () => { await signOut(); goLogin(); });
  focusIfNavigated();
  termsGate((location.pathname.match(/(\w+)\.html$/) || [])[1]); // before first use: the terms and privacy notice (redirects when not yet accepted)
  return true;
}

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

// ---- screens that keep themselves current (docs/CUSTOMER_SYNC.md 4) ----
const EVERY = 30000, MAX_WAIT = 300000;
const dirty = (f) => f.type === "checkbox" || f.type === "radio" ? f.checked !== f.defaultChecked
  : f.tagName === "SELECT" ? [...f.options].some((o) => o.selected !== o.defaultSelected) && ([...f.options].some((o) => o.defaultSelected) || f.selectedIndex > 0)
    : !["hidden", "button", "submit", "file"].includes(f.type) && f.value !== f.defaultValue;

// Nothing the person is doing would be lost by drawing the screen again: no sheet, editor or unapproved card, nobody typing, nothing unsaved, no request running.
export function quiet() {
  if (inFlight() || document.querySelector("dialog[open], [data-editing], .card.ai")) return false;
  const a = document.activeElement;
  if (a?.matches?.("textarea, select, input:not([type=button], [type=submit], [type=checkbox], [type=radio])")) return false;
  return ![...document.querySelectorAll("#content input, #content textarea, #content select")].some(dirty);
}

// Draws the screen again with what arrived, and leaves the person where they were: scroll, open blocks, focus. False: not now, try again soon.
export function redraw(draw) {
  if (!quiet()) return false;
  const box = $("#content"), y = window.scrollY;
  const blocks = new Map([...box.querySelectorAll("details > summary")].map((x) => [x.textContent, x.parentElement.open]));
  const a = box.contains(document.activeElement) ? document.activeElement : null;
  draw();
  for (const x of box.querySelectorAll("details > summary")) if (blocks.has(x.textContent)) x.parentElement.open = blocks.get(x.textContent);
  if (a && !a.isConnected) { // the same control, unless what it would do has changed (data-v)
    const again = a.id ? document.getElementById(a.id) : [...box.getElementsByTagName(a.tagName)].find((n) => n.textContent === a.textContent && n.getAttribute("href") === a.getAttribute("href"));
    if (again && again.dataset.v === a.dataset.v) again.focus({ preventScroll: true }); else focusHeading();
  }
  window.scrollTo(0, y);
  announce("העמוד התעדכן");
  return true;
}

// fn(true) about every 30 seconds while the screen is visible, and at once on return to it. Nothing while hidden or offline; errors wait longer,
// silently. fn reads, and draws with redraw() only when something changed; false from it (not a quiet moment) is tried again in a few seconds.
export function liveRefresh(fn) {
  const every = window.MS_REFRESH_MS || EVERY; // the browser tests shorten it
  let busy = false, fails = 0, due = Date.now() + every;
  const run = async (now) => {
    if (busy || document.visibilityState !== "visible" || navigator.onLine === false || (!now && Date.now() < due) || !quiet()) return;
    busy = true;
    let wait = every;
    try { if ((await fn(true)) === false) wait = Math.min(every, 3000); fails = 0; } catch { wait = Math.min(every * 2 ** ++fails, MAX_WAIT); } finally { busy = false; due = Date.now() + wait; }
  };
  document.addEventListener("visibilitychange", () => run(true));
  addEventListener("pageshow", (e) => { if (e.persisted) run(true); });
  addEventListener("online", () => run(true));
  setInterval(run, Math.min(every, 1000), false);
}
