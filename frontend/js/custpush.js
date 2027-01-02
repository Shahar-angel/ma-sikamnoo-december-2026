// The customer's phone notifications: off until a press on "להדליק התראות", which is the only thing that ever asks the browser.
// One browser subscription, registered once for every saved job. Turning it off never unsubscribes the browser: a professional on the same phone shares it.
import { announce, el } from "./dom.js";
import { jobs, members, portalCall, read, write } from "./device.js";
import { askDevice, canPush, ios, pushKey, registration, standalone } from "./notify.js";

const FLAG = "ms.cust.push";
const isOn = () => canPush && !!read(FLAG) && Notification.permission === "granted";
const IOS = "באייפון התראות עובדות רק אחרי הוספת האפליקציה למסך הבית.";
const BLOCKED = "הדפדפן חסם התראות. אפשר לאפשר אותן בהגדרות האתר, ליד הכתובת. ההודעות בוואטסאפ ממשיכות כרגיל.";

async function subscribe(tokens, publicKey) {
  const reg = await registration();
  const sub = await reg.pushManager.getSubscription() || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: pushKey(publicKey) });
  const j = sub.toJSON();
  for (const t of tokens) await portalCall(t, "/portal/push", "POST", { endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth });
}

// every token on this phone: the saved jobs, and the joinings (which hear of a job that is new)
const all = () => [...jobs(), ...members()].map((j) => j.token);

// a job saved after notifications were turned on is covered too; never fails the saving
export async function cover(token) {
  if (!isOn()) return;
  try { const c = await portalCall(token, "/portal/push"); if (c.enabled) await subscribe([token], c.public_key); } catch { /* the next press on the switch covers it */ }
}

export function pushBlock() {
  const note = el("p", { id: "cpush-note" });
  const btn = el("button", { type: "button", class: "link", id: "cpush", hidden: true });
  const node = el("div", { class: "cust-push noprint", role: "group", "aria-label": "התראות לטלפון", hidden: true }, note, btn); // one quiet line
  let cfg = null, busy = false;
  const draw = () => {
    const on = isOn(), blocked = !on && canPush && Notification.permission === "denied";
    note.textContent = blocked ? BLOCKED : on ? "ההתראות פועלות." : "הודעה לטלפון כשמשהו מחכה לכם?";
    btn.textContent = on ? "לכבות התראות" : "להדליק התראות";
    btn.hidden = blocked;
  };
  async function press() {
    if (busy) return;
    busy = true; btn.setAttribute("aria-disabled", "true");
    try {
      const tokens = all();
      if (isOn()) {
        for (const t of tokens) await portalCall(t, "/portal/push/off", "POST");
        write(FLAG, null); announce("ההתראות כבויות");
      } else if (await askDevice() === "granted") {
        await subscribe(tokens, cfg.public_key);
        write(FLAG, "1"); announce("✓ ההתראות פועלות");
      } else announce(Notification.permission === "denied" ? BLOCKED : "לא נבחר. אפשר ללחוץ שוב.", { error: true });
      draw();
      if (btn.hidden) { note.setAttribute("tabindex", "-1"); note.focus(); }
    } catch (e) { announce(e.message || "לא הצלחנו. נסו שוב.", { error: true }); }
    finally { busy = false; btn.removeAttribute("aria-disabled"); }
  }
  btn.addEventListener("click", press);
  (async () => {
    if (!all().length) return;
    if (ios && !standalone) { note.textContent = IOS; node.hidden = false; return; }
    if (!canPush) return;
    try { cfg = await portalCall(all()[0], "/portal/push"); } catch { return; }
    if (!cfg.enabled) return;
    draw(); node.hidden = false;
  })();
  return node;
}
