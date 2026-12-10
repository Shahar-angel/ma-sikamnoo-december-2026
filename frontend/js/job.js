// job.html?id=: the summary of one job: what was done, what was agreed (itemised bill from the server), the visit separately, and the story in order.
// Every amount is the server's; the page never adds. Files are not shown until there is an upload route (then they return here).
import { api } from "./api.js";
import { $, el, put, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { approvals, jobParts, printOpen } from "./jobview.js";
import { summaryMsg, changeSheet, estimateSheet, finishSheet, noteForm, resendButton, startSheet, treatButtons } from "./jobactions.js";
import { visitSheet } from "./visit.js";
import { boot, APPT_KIND, WO_STATUS, UUID, fmtD, guard, liveRefresh, q, stateTag } from "./ui.js";

const id = new URLSearchParams(location.search).get("id") || "";
const content = $("#content");

if (boot("job")) {
  voiceOn("job");
  printOpen();
  if (!UUID.test(id)) content.replaceChildren(stateBox("error", "העבודה לא נמצאה. חזרו לחיפוש."));
  else { guard(content, load); liveRefresh(load); }
}

let lastSig = "";
// silent=true: a refresh while the page is open; it re-draws only when the job changed
async function load(silent = false) {
  const w = await api(`/work-orders/${id}`);
  const cust = await api(`/customers/${w.customer_id}`);
  const when = fmtD(w.completed_at || w.opened_at || w.created_at);
  const again = () => guard(content, load);
  const { parts, sum, events, appts, sig, bill, agreements } = await jobParts(w, { open: true, cust, again });
  if (silent && sig + w.status === lastSig) return;
  lastSig = sig + w.status;
  $("#h1").textContent = w.title;
  document.title = `${cust.full_name} – ${w.title} – ${when}`; // the PDF's file name
  const print = el("button", { type: "button", class: "btn secondary block noprint", id: "print" }, "הורדה כ-PDF / הדפסה");
  print.addEventListener("click", () => window.print());
  const set = el("button", { type: "button", class: "btn secondary block noprint", id: "set-visit" }, "ביקור נוסף");
  set.addEventListener("click", () => visitSheet({ woId: w.id, phone: cust.phone, name: cust.full_name, address: w.address || cust.address, opener: set, saved: again }));
  const live = !["completed", "closed"].includes(w.status);
  const btn = (id, text, sheet) => { const b = el("button", { type: "button", class: "btn secondary block noprint", id }, text); b.addEventListener("click", () => sheet({ w, cust, opener: b, saved: again })); return b; };
  // a visit whose time has passed and has no note yet: "מה היה בביקור?"
  const notes = live ? appts.filter((a) => a.status !== "cancelled" && Date.parse(a.starts_at) < Date.now() && !events.some((e) => e.source_reference === `visit_note:${a.id}`))
    .map((appt) => noteForm({ w, appt, kindName: APPT_KIND[appt.kind] || "ביקור", saved: again })) : [];
  const treat = live ? treatButtons({ w, cust, appts, again }) : [];
  const next = live ? el("div", { class: "form", role: "group", "aria-label": "מה הלאה" }, set, w.status !== "in_progress" ? btn("start-work", "התחלת העבודה", startSheet) : null, ...(treat.length ? treat : [btn("next-estimate", "הצעת מחיר", estimateSheet)]), btn("next-change", "תוספת", changeSheet), btn("next-finish", "סיום", finishSheet)) : null;
  const fb = events.find((e) => e.source_reference === "feedback");
  const after = !live ? el("div", { class: "form noprint" }, resendButton({ id: "resend-summary", text: "שליחת הסיכום ללקוח בוואטסאפ", w, cust, body: summaryMsg(w) })) : null;
  const feedback = fb ? el("div", { class: "card", role: "group", "aria-labelledby": "fb-h" }, el("h2", { id: "fb-h" }, "משוב הלקוח"), stateTag("ok", "הלקוח כתב"), el("p", { class: "said" }, fb.description.replace(/^משוב הלקוח: /, ""))) : null;
  put(content,
    el("p", {}, el("a", { href: `/pages/customer.html?${q({ id: w.customer_id })}` }, cust.full_name), " · ", WO_STATUS[w.status] || w.status, " · ", when),
    w.address ? el("p", { class: "mut" }, w.address) : null,
    el("p", { class: "print-only" }, `${cust.full_name} · ${w.title} · ${when}`),
    sum.pending_total !== "0.00" ? el("p", { class: "tag", id: "waiting" }, `ממתין לתשובה של ${cust.full_name}`) : null,
    ...notes, feedback, ...approvals(bill, agreements), ...parts, next, after, print);
}
