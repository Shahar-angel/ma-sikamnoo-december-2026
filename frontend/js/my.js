// my.html, the customer's "העבודות שלי": one card per saved job. A press opens the SAME page as the WhatsApp link (portal.js).
// Nothing here can be done that the link cannot: look, answer there, remove from this phone.
import { $, announce, clearAnnounce, el, focusHeading, openSheet, showErrors, stateBox } from "./dom.js";
import { GONE, forget, jobs, portalCall, saveJob, setRole, write } from "./device.js";
import { bdi, fmtDT, guard } from "./ui.js";
import { findToken } from "./link.js";
import { cover, pushBlock } from "./custpush.js";
import { ios, standalone } from "./notify.js";

const content = $("#content");
const ORDER = ["waiting", "work", "visit", "open", "finished"];
const ASKS = { appointment: "מועד ביקור", agreement: "הצעת מחיר", permission: "עבודה נוספת", change_request: "תוספת" };
const LINE = { waiting: ["st-act", "מחכה לאישור שלכם: "], work: ["st-ok", "העבודה בביצוע"], visit: ["st-hold", "ביקור ב-"], open: ["st-hold", "אין כרגע דבר שמחכה לכם"], finished: ["st-ok", "העבודה הסתיימה"] };
const NOT_OURS = "לא מצאנו כאן קישור של מה סיכמנו. העתיקו את כל ההודעה מהוואטסאפ והדביקו כאן.";
const DEAD_LINK = "הקישור פג תוקף או אינו תקין. בקשו מבעל המקצוע קישור חדש.";
const open = (id) => `/pages/portal.html?app=${encodeURIComponent(id)}`;

// ---- "add to the home screen": only here, and gone for good once dismissed ----
const INSTALL_OFF = "ms.install.off";
let installEvent = null;
const install = el("div", { class: "card cust-install noprint", role: "group", "aria-labelledby": "inst-h", hidden: true });
function drawInstall() {
  let off = false; try { off = !!localStorage.getItem(INSTALL_OFF); } catch { /* shown */ }
  install.hidden = off || standalone || (!installEvent && !ios);
  if (install.hidden) return;
  const no = el("button", { type: "button", class: "link", id: "inst-no" }, "לא תודה");
  no.addEventListener("click", () => { write(INSTALL_OFF, "1"); install.hidden = true; focusHeading(); });
  const yes = installEvent ? el("button", { type: "button", class: "btn secondary block", id: "inst-yes" }, "להוסיף למסך הבית") : null;
  yes?.addEventListener("click", async () => { const e = installEvent; installEvent = null; await e.prompt(); drawInstall(); });
  install.replaceChildren(el("h2", { id: "inst-h" }, "קיצור דרך בטלפון"),
    el("p", {}, installEvent ? "אפשר להוסיף את מה סיכמנו למסך הבית." : "באייפון: לוחצים על כפתור השיתוף, ואז \"הוספה למסך הבית\". באפליקציה שנוספה מדביקים שוב את הקישור מהוואטסאפ."),
    ...[yes, no].filter(Boolean));
}
addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e; drawInstall(); });

// ---- adding a job ----
function addBox() {
  const box = el("textarea", { id: "paste", rows: 3, dir: "auto", "aria-describedby": "paste-hint" });
  const go = el("button", { type: "submit", class: "btn primary block", id: "paste-go" }, "הוספה");
  const form = el("form", { class: "card form cust-add", novalidate: true, "aria-labelledby": "add-h" }, el("h2", { id: "add-h" }, "הוספת עבודה"),
    el("div", { class: "field" }, el("label", { for: "paste" }, "הדביקו את הקישור מהוואטסאפ"), el("span", { class: "hint", id: "paste-hint" }, "אפשר להדביק את כל ההודעה."), box,
      el("span", { class: "error", id: "paste-err" })), go);
  let busy = false;
  const fail = (message) => showErrors([box], [{ input: box, message }]);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    clearAnnounce();
    const base = window.MS_CONFIG.portalBase;
    let theirs = null; try { theirs = base && new URL(base).origin; } catch { /* only this address */ }
    const token = findToken(box.value, [location.origin, theirs]);
    if (!token) { fail(box.value.trim() ? NOT_OURS : "יש להדביק כאן את הקישור."); return; }
    showErrors([box], []);
    busy = true; go.setAttribute("aria-disabled", "true");
    try {
      const made = await saveJob(token);
      setRole("customer");
      await cover(jobs().find((j) => j.id === made.id).token);
      if (jobs().length === 1) { location.assign(open(made.id)); return; }
      await guard(content, () => load("✓ העבודה נוספה"));
    } catch (e) { fail(e.gone ? DEAD_LINK : e.message); }
    finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
  return form;
}

// ---- the list ----
function confirmRemove(card, opener) {
  const yes = el("button", { type: "button", class: "btn primary block", id: "rm-yes" }, "כן, להסיר");
  const no = el("button", { type: "button", class: "btn secondary block", id: "rm-no" }, "לא, להשאיר");
  const dlg = openSheet("להסיר מהטלפון?", el("div", { class: "form" }, el("p", {}, card.business, " · ", card.title),
    el("p", { class: "mut" }, "העבודה עצמה לא משתנה. כדי להחזיר אותה מדביקים שוב את הקישור מהוואטסאפ."), yes, no), opener);
  no.addEventListener("click", () => dlg.close());
  yes.addEventListener("click", async () => {
    yes.setAttribute("aria-disabled", "true");
    try { await portalCall(card.token, "/portal/app/remove", "POST"); }
    catch (e) { if (!e.gone) { yes.removeAttribute("aria-disabled"); announce(e.message, { error: true }); return; } } // not removed on the server: kept here, press again
    forget(card.id);
    dlg.close();
    await guard(content, () => load("✓ העבודה הוסרה מהטלפון"));
    focusHeading();
  });
}

function item(card) {
  const [cls, words] = LINE[card.state] || LINE.open;
  const remove = el("button", { type: "button", class: "link", id: `rm-${card.id}`, "aria-label": `הסרה מהטלפון: ${card.business}, ${card.title}` }, "הסרה מהטלפון");
  remove.addEventListener("click", () => confirmRemove(card, remove));
  return el("li", { class: "cust-job" }, el("a", { class: "item", href: open(card.id) }, el("span", { class: "name" }, card.business), el("span", {}, card.title),
    el("span", { class: `tag ${cls}` }, words, card.asks?.map((a) => ASKS[a]).join(", "), card.visit_at ? bdi(fmtDT(card.visit_at)) : null)), remove);
}

let first = true;
async function load(message) {
  let removed = false;
  try { removed = !!sessionStorage.getItem("ms.cust.gone"); sessionStorage.removeItem("ms.cust.gone"); } catch { /* no line */ }
  const cards = (await Promise.all(jobs().map(async (j) => {
    try { return { ...(await portalCall(j.token, "/portal/app")), id: j.id, token: j.token }; } catch (e) {
      if (!e.gone) throw e; // offline or a server error: nothing is deleted; guard() shows "לנסות שוב"
      forget(j.id); removed = true; return null;
    }
  }))).filter(Boolean).sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state));
  if (first && !removed && !new URLSearchParams(location.search).has("list") && cards.length === 1) { location.replace(open(cards[0].id)); return; }
  first = false;
  content.replaceChildren(...[
    cards.length ? el("ul", { class: "list" }, ...cards.map(item)) : stateBox("empty", "כאן יופיעו העבודות ששלחו לכם. העתיקו את ההודעה מהוואטסאפ והדביקו אותה למטה."),
    addBox(), pushBlock(), install,
    el("p", { class: "links noprint" }, el("a", { class: "link", id: "to-pro", href: "/pages/start.html?as=pro" }, "אני בעל מקצוע")),
  ].filter(Boolean));
  drawInstall();
  if (removed) announce(GONE); // one quiet line, at the top
  if (message) announce(message);
}

guard(content, load);
