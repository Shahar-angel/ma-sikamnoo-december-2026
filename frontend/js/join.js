// join.html#<token>: the invitation from the first WhatsApp message. Looking joins nothing; the press on "הצטרפות" does (docs/CUSTOMER_SYNC.md).
// The token stays in this variable only, not in the address bar or history, and is sent as X-Portal-Token.
import { $, announce, clearAnnounce, el, stateBox } from "./dom.js";
import { join, portalCall, role, setRole } from "./device.js";
import { guard } from "./ui.js";
import { cover } from "./custpush.js";
import { ios, standalone } from "./notify.js";

const token = decodeURIComponent(location.hash.slice(1));
const address = `${location.origin}${location.pathname}#${token}`;
history.replaceState(null, "", location.pathname);
const content = $("#content");
const BAD = "ההזמנה פגה או אינה תקינה. בקשו מבעל המקצוע הזמנה חדשה.";
const dead = () => { content.replaceChildren(stateBox("error", BAD), el("p", { class: "links" }, el("a", { class: "link", href: "/pages/my.html?list=1" }, "לעבודות שלי"))); announce(BAD, { error: true }); };

// an iPhone's installed app does not share Safari's storage: joining works right here, and the same link pasted there joins the app too
function iphone() {
  const copy = el("button", { type: "button", class: "link", id: "join-copy" }, "העתקת הקישור");
  copy.addEventListener("click", async () => {
    clearAnnounce();
    try { await navigator.clipboard.writeText(address); announce("✓ הקישור הועתק. פתחו את האפליקציה והדביקו אותו שם."); }
    catch { announce("לא הצלחנו להעתיק. אפשר להעתיק את ההודעה מהוואטסאפ.", { error: true }); }
  });
  return el("p", { class: "mut", id: "join-ios" }, "רוצים גם אייקון במסך הבית? לוחצים על כפתור השיתוף, ואז \"הוספה למסך הבית\". באפליקציה שנוספה מדביקים את אותו קישור. ", copy);
}

async function load() {
  let business;
  try { ({ business } = await portalCall(token, "/portal/join")); } catch (e) { if (e.gone) { dead(); return; } throw e; }
  const title = `להצטרף לאפליקציה של ${business}?`;
  $("#h1").textContent = title;
  document.title = `${title} – מה סיכמנו`;
  const go = el("button", { type: "button", class: "btn primary block", id: "join" }, "הצטרפות");
  let busy = false;
  go.addEventListener("click", async () => {
    if (busy) return;
    busy = true; clearAnnounce(); go.setAttribute("aria-disabled", "true");
    try {
      const m = await join(token);
      if (!role()) setRole("customer"); // never changes a stored choice
      await cover(m.token);
      location.assign("/pages/my.html?list=1");
    } catch (e) { busy = false; go.removeAttribute("aria-disabled"); if (e.gone) dead(); else announce(e.message, { error: true }); }
  });
  content.replaceChildren(...[el("p", {}, "כל מה שנשלח אליכם במקום אחד, ומתעדכן לבד."), go, ios && !standalone ? iphone() : null].filter(Boolean));
}

if (!/^[A-Za-z0-9_-]{43}$/.test(token)) dead(); else guard(content, load);
