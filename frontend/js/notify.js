// Phone notifications. ONE choice per account, made in the profile settings (profiles.notifications); nothing else anywhere asks, subscribes or shows one.
// With "yes", each device still needs the browser's own permission, once: that is offered only in settings (notifyDevice). On = this browser is subscribed to Web Push
// (the server sends when a customer acts, even with the app closed); without push (no server keys, or the browser cannot) the app notifies only while it is open.
import { api } from "./api.js";
import { announce, el } from "./dom.js";

// one browser subscription serves both sides of the app on a shared phone; which side registered it is remembered here
const stored = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
const store = (k, v) => { try { localStorage.setItem(k, v); } catch { /* asked again next time */ } };
const customersOnly = () => !!stored("ms.cust.push") && !stored("ms.pro.push");

const demo = !!(window.MS_CONFIG && window.MS_CONFIG.demo);
const hasNotification = "Notification" in window;
export const canPush = !demo && "serviceWorker" in navigator && "PushManager" in window && hasNotification;
export const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

export const IOS_NOTE = "באייפון צריך קודם להוסיף את האפליקציה למסך הבית: לוחצים על כפתור השיתוף בדפדפן, בוחרים \"הוספה למסך הבית\", פותחים את האפליקציה משם, וחוזרים לכאן להפעיל.";
export const pushKey = (b64) => Uint8Array.from(atob(b64.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(b64.length / 4) * 4, "=")), (c) => c.charCodeAt(0));

// Chrome may show only a quiet prompt (the question stays unanswered), and a blocked site is never asked again: both say where to allow it
const WAITING = "מחכים לאישור בדפדפן. לא קפצה שאלה? לחצו על הסמל שליד הכתובת, ואז הרשאות, התראות, אישור.";
const ON_HOME = "תשובות מלקוחות תמיד מופיעות בדף הבית, תחת \"חדש מהלקוחות\".";
const BLOCKED = "הדפדפן חסם התראות. " + ON_HOME + " להפעלה: לוחצים על הסמל שליד הכתובת, ואז הרשאות, התראות, אישור, ומרעננים את הדף. צריך שגם בהגדרות הטלפון יהיו מותרות התראות ל-Chrome.";

let cfg = null;
async function config() {
  if (!cfg) { try { cfg = await api("/push/config"); } catch { cfg = { enabled: false }; } }
  return cfg;
}
export async function registration() {
  await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  return navigator.serviceWorker.ready;
}
// Must be called from a press: the browser asks only on a user gesture. hold gets the resolver, so the caller can settle a question that never answers.
const askPermission = (hold) => new Promise((done) => { hold?.(done); try { const r = Notification.requestPermission(done); if (r && r.then) r.then(done, done); } catch { done("default"); } }); // old Safari takes a callback
async function subscribe() {
  const reg = await registration(), c = await config();
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: pushKey(c.public_key) });
  const j = sub.toJSON();
  await api("/push/subscriptions", { method: "POST", body: { endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth } });
  store("ms.pro.push", "1");
  return sub;
}

// the state of this browser: "push" (subscribed), "page" (in-page notifications on), "off", "denied", "na" (nothing possible), with a reason in words
export async function notifyState() {
  const c = await config();
  const perm = hasNotification ? Notification.permission : "none";
  if (canPush && c.enabled) {
    if (perm === "denied") return { mode: "push", on: false, blocked: true };
    if (perm === "granted") { const sub = await (await registration()).pushManager.getSubscription(); if (sub && !customersOnly()) return { mode: "push", on: true, sub }; }
    return { mode: "push", on: false };
  }
  if (hasNotification) return { mode: "page", on: perm === "granted", blocked: perm === "denied", why: demo ? "demo" : ios && !standalone ? "ios" : c.enabled ? "browser" : "server" };
  return { mode: "none", on: false, why: ios && !standalone ? "ios" : "browser" };
}
// The account said "no": this device stops too (best effort; the server sends nothing anyway).
export async function notifyOff() {
  try {
    const st = await notifyState();
    if (!st.sub) return;
    await api("/push/subscriptions/off", { method: "POST", body: { endpoint: st.sub.endpoint } });
    if (!stored("ms.cust.push")) await st.sub.unsubscribe(); // the customer side of this phone shares it
  } catch { /* nothing is sent to an account that said no */ }
}

// The browser's question. Call it from a press (a user gesture); it resolves "granted", "denied" or "default" and never hangs.
export function askDevice() {
  if (!hasNotification || Notification.permission !== "default") return Promise.resolve(hasNotification ? Notification.permission : "none");
  return Promise.race([askPermission(), new Promise((r) => setTimeout(r, 12000, "default"))]);
}

// Settings only, and only when the saved choice is "yes": what this device does now, and the one press that allows it.
export function notifyDevice() {
  const note = el("p", { id: "push-note" });
  const btn = el("button", { type: "button", class: "btn secondary block", id: "push-enable", hidden: true }, "להפעיל במכשיר הזה");
  const node = el("div", { class: "card push-card", role: "group", "aria-labelledby": "push-h" }, el("h2", { id: "push-h" }, "התראות במכשיר הזה"), note, btn,
    el("p", { class: "mut", id: "push-ios", hidden: !ios || standalone }, IOS_NOTE));
  let st = null, busy = false, answer = null; // answer: settles the pending permission question
  const show = (s, msg) => {
    st = s;
    note.textContent = msg || (s.blocked ? BLOCKED
      : s.mode === "none" ? (s.why === "ios" ? "" : "הדפדפן הזה לא תומך בהתראות. " + ON_HOME)
      : s.on ? (s.mode === "push" ? "פעיל. תקבלו הודעה גם כשהאפליקציה סגורה." : "פעיל. ההתראות יופיעו רק כשהאפליקציה פתוחה.")
      : "עוד לא הופעל במכשיר הזה. לוחצים על הכפתור, והדפדפן שואל פעם אחת אם לאשר.");
    note.hidden = !note.textContent;
    btn.hidden = s.on || s.blocked || s.mode === "none";
  };
  async function enable(granted) {
    if (busy || !st) return;
    busy = true; btn.setAttribute("aria-disabled", "true");
    try {
      if (!granted) { note.textContent = WAITING; announce(WAITING); }
      const perm = await (granted || askPermission((done) => { answer = done; }));
      answer = null;
      if (perm !== "granted") { show({ ...st, on: false, blocked: perm === "denied" }, perm === "denied" ? undefined : "לא נבחר. אפשר ללחוץ שוב."); announce(perm === "denied" ? BLOCKED : "לא נבחר", { error: true }); return; }
      if (st.mode === "push" && !st.sub) show({ mode: "push", on: true, sub: await subscribe() });
      else show({ ...st, on: true, blocked: false });
      announce("התראות פעילות במכשיר הזה");
      if (document.activeElement === btn || document.activeElement === document.body) { note.setAttribute("tabindex", "-1"); note.focus(); }
    } catch (e) { if (e.status !== 401) { const m = e.message || "לא הצלחנו להפעיל את ההתראות. נסו שוב."; show(st, m); btn.hidden = false; announce(m, { error: true }); } }
    finally { busy = false; btn.removeAttribute("aria-disabled"); }
  }
  // allowed or blocked in the site settings: the pending question may never settle by itself, so it is settled here; otherwise the state is read again
  async function sync() {
    if (!node.isConnected) return;
    if (answer) { if (Notification.permission !== "default") answer(Notification.permission); return; }
    if (busy || !st) return;
    try { const s = await notifyState(); if (!busy) show(s); } catch { /* the block stays as it was */ }
  }
  document.addEventListener("visibilitychange", sync);
  navigator.permissions?.query({ name: "notifications" }).then((p) => p.addEventListener("change", sync), () => {});
  btn.addEventListener("click", () => enable());
  show({ mode: "none", on: false, why: "browser" }, "בודקים…");
  const ready = notifyState().then((s) => show(s), () => show({ mode: "none", on: false, why: "browser" }));
  return { node, ready, enable };
}
