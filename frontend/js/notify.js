// "התראות לטלפון": one switch, used on the profile and on home. On = this browser is subscribed to Web Push (the server sends when a customer acts, even with the app closed).
// Without push (the server has no keys yet, or the browser cannot) the same switch falls back to the in-page notification: it shows only while the app is open.
// The browser asks for permission only on the press of the switch (a user gesture), never on load.
import { api } from "./api.js";
import { announce, clearAnnounce, el } from "./dom.js";

const demo = !!(window.MS_CONFIG && window.MS_CONFIG.demo);
const hasNotification = "Notification" in window;
const canPush = !demo && "serviceWorker" in navigator && "PushManager" in window && hasNotification;
const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const PAGE_OFF = "ms.notify.page.off"; // the in-page fallback has no browser-side "off": the choice is kept here
const ASKED = "ms.notify.asked"; // the question after a send was answered in this browser: never shown again

export const IOS_NOTE = "באייפון צריך קודם להוסיף את האפליקציה למסך הבית: לוחצים על כפתור השיתוף בדפדפן, בוחרים \"הוספה למסך הבית\", פותחים את האפליקציה משם, וחוזרים לכאן להפעיל.";
const key = (b64) => Uint8Array.from(atob(b64.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(b64.length / 4) * 4, "=")), (c) => c.charCodeAt(0));

// Chrome may show only a quiet prompt (the question stays unanswered), and a blocked site is never asked again: both say where to allow it
const WAITING = "מחכים לאישור בדפדפן. לא קפצה שאלה? לחצו על הסמל שליד הכתובת, ואז הרשאות, התראות, אישור.";
const ON_HOME = "תשובות מלקוחות תמיד מופיעות בדף הבית, תחת \"חדש מהלקוחות\".";
const BLOCKED = "הדפדפן חסם התראות. " + ON_HOME + " להפעלה: לוחצים על הסמל שליד הכתובת, ואז הרשאות, התראות, אישור, ומרעננים את הדף. צריך שגם בהגדרות הטלפון יהיו מותרות התראות ל-Chrome.";

let cfg = null;
async function config() {
  if (!cfg) { try { cfg = await api("/push/config"); } catch { cfg = { enabled: false }; } }
  return cfg;
}
async function registration() {
  await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  return navigator.serviceWorker.ready;
}
// Must be called from a press: the browser asks only on a user gesture. hold gets the resolver, so the caller can settle a question that never answers.
const askPermission = (hold) => new Promise((done) => { hold?.(done); try { const r = Notification.requestPermission(done); if (r && r.then) r.then(done, done); } catch { done("default"); } }); // old Safari takes a callback
async function subscribe() {
  const reg = await registration(), c = await config();
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key(c.public_key) });
  const j = sub.toJSON();
  await api("/push/subscriptions", { method: "POST", body: { endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth } });
  return sub;
}

// "להודיע לך כשהלקוח עונה?", shown under the result of a send (visit.js waLinkNode). notifyPrepare() first, so the block is drawn with the result and nothing moves afterwards.
export const notifyPrepare = () => (canPush ? config() : null);
export function notifyAsk() {
  let asked = null;
  try { asked = localStorage.getItem(ASKED); } catch { /* asked once more at most */ }
  if (!canPush || !cfg?.enabled || (ios && !standalone) || Notification.permission !== "default" || asked || document.getElementById("notify-ask")) return null;
  const done = () => { try { localStorage.setItem(ASKED, "1"); } catch { /* shown again at most */ } };
  const yes = el("button", { type: "button", class: "btn secondary block", id: "notify-yes" }, "כן, להודיע לי");
  const no = el("button", { type: "button", class: "link", id: "notify-no" }, "לא עכשיו");
  const line = el("p", { id: "notify-q" }, "להודיע לך כשהלקוח עונה?");
  const box = el("div", { class: "form", id: "notify-ask", role: "group", "aria-labelledby": "notify-q" }, line, yes, no);
  const say = (s) => { line.textContent = s; announce(s); };
  no.addEventListener("click", () => { done(); const wa = box.previousElementSibling; box.remove(); wa?.focus(); });
  yes.addEventListener("click", async () => {
    done();
    const answer = askPermission(); // still inside the press
    yes.remove(); no.remove(); line.setAttribute("tabindex", "-1"); line.focus();
    say("מחכים לאישור בדפדפן. אפשר להמשיך כרגיל. " + ON_HOME);
    try {
      if (await answer !== "granted") return say(ON_HOME);
      await subscribe(); say("מעולה. נודיע לך כשהלקוח עונה.");
    } catch { say(ON_HOME); }
  });
  setTimeout(() => { if (yes.isConnected) announce(line.textContent); }, 1500); // after the result's own announcement
  return box;
}

// the state of this browser: "push" (subscribed), "page" (in-page notifications on), "off", "denied", "na" (nothing possible), with a reason in words
export async function notifyState() {
  const c = await config();
  const perm = hasNotification ? Notification.permission : "none";
  if (canPush && c.enabled) {
    if (perm === "denied") return { mode: "push", on: false, blocked: true };
    if (perm === "granted") { const sub = await (await registration()).pushManager.getSubscription(); if (sub) return { mode: "push", on: true, sub }; }
    return { mode: "push", on: false };
  }
  if (hasNotification) return { mode: "page", on: perm === "granted" && localStorage.getItem(PAGE_OFF) !== "1", blocked: perm === "denied", why: demo ? "demo" : ios && !standalone ? "ios" : c.enabled ? "browser" : "server" };
  return { mode: "none", on: false, why: ios && !standalone ? "ios" : "browser" };
}
// does the app itself show a notification while it is open (only when push is not doing it)
export const inPageOn = (st) => st.mode === "page" && st.on;

export function notifyCard() {
  const label = el("span", { class: "switch-text", id: "push-label" }, "התראות לטלפון: כבוי");
  const sw = el("button", { type: "button", class: "switch", id: "push-switch", role: "switch", "aria-checked": "false", "aria-describedby": "push-note" },
    label, el("span", { class: "switch-track", "aria-hidden": "true" }, el("span", { class: "switch-knob" })));
  const note = el("p", { class: "mut", id: "push-note" });
  const iosNote = el("p", { class: "mut", id: "push-ios", hidden: !ios || standalone }, IOS_NOTE);
  const node = el("div", { class: "card push-card", role: "group", "aria-labelledby": "push-h" }, el("h2", { id: "push-h" }, "התראות לטלפון"),
    el("p", {}, "הודעה לטלפון כשלקוח מאשר, דוחה, שואל או מבקש מועד אחר, בדיוק כמו בוואטסאפ."), sw, note, iosNote);
  let st = null, busy = false, answer = null; // answer: settles the pending permission question
  const show = (s, msg) => {
    st = s;
    sw.setAttribute("aria-checked", String(!!s.on));
    sw.toggleAttribute("aria-disabled", s.mode === "none");
    label.textContent = `התראות לטלפון: ${s.on ? "פעיל" : "כבוי"}`;
    note.textContent = msg || (s.blocked ? BLOCKED
      : s.mode === "none" ? (s.why === "ios" ? "" : "הדפדפן הזה לא תומך בהתראות.")
      : s.mode === "page" ? (s.why === "server" ? "התראות לטלפון עדיין לא זמינות באתר. אפשר להפעיל התראה שמופיעה בזמן שהאפליקציה פתוחה." : "ההתראות יופיעו רק כשהאפליקציה פתוחה.")
      : s.on ? "פעיל. תקבלו הודעה גם כשהאפליקציה סגורה." : "כבוי. ההפעלה מבקשת רשות מהדפדפן.");
    iosNote.hidden = !(ios && !standalone);
  };
  async function toggle() {
    if (busy || !st || st.mode === "none") return;
    if (st.blocked && Notification.permission === "denied") { show(st); announce(BLOCKED, { error: true }); return; }
    busy = true; sw.setAttribute("aria-busy", "true");
    try {
      if (st.on) {
        if (st.mode === "push") { const sub = st.sub; await api("/push/subscriptions/off", { method: "POST", body: { endpoint: sub.endpoint } }); await sub.unsubscribe(); }
        else localStorage.setItem(PAGE_OFF, "1");
        show({ ...st, on: false, sub: undefined }); announce("התראות לטלפון כבויות");
      } else {
        note.textContent = WAITING; announce(WAITING);
        const perm = await askPermission((done) => { answer = done; });
        answer = null; clearAnnounce();
        if (perm !== "granted") { show({ ...st, on: false, blocked: perm === "denied" }, perm === "denied" ? undefined : "לא נבחר. אפשר ללחוץ שוב על המתג."); announce(perm === "denied" ? BLOCKED : "לא נבחר", { error: true }); return; }
        if (st.mode === "push") {
          show({ mode: "push", on: true, sub: await subscribe() });
        } else { localStorage.removeItem(PAGE_OFF); show({ ...st, on: true, blocked: false }); }
        announce("התראות לטלפון פעילות");
      }
    } catch (e) { if (e.status !== 401) { announce(e.message || "לא הצלחנו להפעיל את ההתראות. נסו שוב.", { error: true }); show(st, e.message || "לא הצלחנו להפעיל את ההתראות. נסו שוב."); } }
    finally { busy = false; sw.removeAttribute("aria-busy"); }
  }
  // allowed or blocked in the site settings: the pending question may never settle by itself, so it is settled here; otherwise the card is read again
  async function sync() {
    if (!node.isConnected) return;
    if (answer) { if (Notification.permission !== "default") answer(Notification.permission); return; }
    if (busy || !st || st.mode === "none") return;
    try { const s = await notifyState(); if (!busy) show(s); } catch { /* the card stays as it was */ }
  }
  document.addEventListener("visibilitychange", sync);
  navigator.permissions?.query({ name: "notifications" }).then((p) => p.addEventListener("change", sync), () => {});
  sw.addEventListener("click", toggle);
  show({ mode: "none", on: false, why: "browser" }, "בודקים…");
  const ready = notifyState().then((s) => { show(s); return s; }, () => { const s = { mode: "none", on: false, why: "browser" }; show(s); return s; });
  return { node, ready, get state() { return st; } };
}
