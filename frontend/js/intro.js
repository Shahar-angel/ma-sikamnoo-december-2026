// "איך זה עובד": one short screen, three steps with small pictures. Opens by itself once (a new professional with no customers yet; remembered on this
// device as ms.intro) and again any time from the page menu.
import { el, openSheet } from "./dom.js";

const STEPS = [
  ["M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3", "מקליטים", "לוחצים על הכפתור ואומרים מי הלקוח, מה צריך לעשות וכמה עולה. אפשר גם להקליד."],
  ["M4 5h16v14H4zM8 12l3 3 5-6", "בודקים", "עוברים על הכרטיס. אם הכול נכון לוחצים \"נכון\", ואם לא, \"לתקן\"."],
  ["M4 20l1.5-4A8 8 0 1 1 9 19.5zM9 9.5c0 3 2.5 5.5 5.5 5.5", "שולחים בוואטסאפ", "כל הסיכום בהודעה אחת. בסופה קישור, והלקוח לוחץ מאשר או לא מאשר."],
];

function picture(d) {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
  p.setAttribute("d", d);
  s.append(p);
  return s;
}

export function showIntro(opener) {
  try { localStorage.setItem("ms.intro", "1"); } catch { /* private mode: it may show again */ }
  const go = el("button", { type: "button", class: "btn primary block", id: "intro-go" }, "מתחילים");
  const dlg = openSheet("איך זה עובד", el("div", { class: "form intro" },
    el("ol", {}, ...STEPS.map(([d, head, text]) => el("li", {}, el("span", { class: "intro-pic" }, picture(d)), el("div", {}, el("h3", {}, head), el("p", {}, text))))),
    el("p", { class: "mut" }, "ב\"לקוחות\" מוצאים לקוח בשם, בטלפון או בכתובת, ורואים מי מחכה לכם. ב\"השבוע שלי\" הביקורים שאושרו, לפי שעות."),
    el("p", { class: "mut" }, "רוצים ביקור אבחון לפני הצעת המחיר? אפשר להפעיל ב\"פרופיל\"."),
    go), opener || document.getElementById("main"));
  go.addEventListener("click", () => dlg.close());
  go.focus();
  return dlg;
}

// the first visit of someone with no customers yet; never twice on the same device
export function firstIntro(customers) {
  let seen = true;
  try { seen = !!localStorage.getItem("ms.intro"); } catch { /* no storage: do not nag on every visit */ }
  if (!seen && !customers && !document.querySelector("dialog[open]")) { showIntro(); document.querySelector("dialog .sheet-head button").textContent = "דילוג"; }
}
