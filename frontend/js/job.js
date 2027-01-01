// job.html?id=: the file of one job. The same screen as the customer card (stageview.js): the CURRENT stage with one primary action, everything earlier under "שלבים קודמים".
// Every amount is the server's; the page never adds. Files are not shown until there is an upload route (then they return here).
import { api } from "./api.js";
import { $, el, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { jobParts, printOpen } from "./jobview.js";
import { flowOf, latestEstimate } from "./stage.js";
import { mountStage } from "./stageview.js";
import { diagOn, loadProfile } from "./wrap.js";
import { boot, WO_STATUS, UUID, fmtD, guard, liveRefresh, q } from "./ui.js";

const id = new URLSearchParams(location.search).get("id") || "";
const content = $("#content");

if (boot("job")) {
  voiceOn("job");
  printOpen();
  if (!UUID.test(id)) content.replaceChildren(stateBox("error", "העבודה לא נמצאה. חזרו לחיפוש."));
  else { guard(content, load); liveRefresh(load); }
}

let lastSig = "";
// silent=true: a refresh while the page is open; it re-draws only when the job changed, and never over an estimate that is being edited
async function load(silent = false) {
  if (silent && content.querySelector("[data-editing]")) return;
  const w = await api(`/work-orders/${id}`);
  const cust = await api(`/customers/${w.customer_id}`);
  await loadProfile();
  const when = fmtD(w.completed_at || w.opened_at || w.created_at);
  const again = () => guard(content, load);
  const { parts, sum, events, appts, sig, bill, agreements, changes, permissions } = await jobParts(w, { open: true, cust, again });
  const now = sig + w.status + w.address + JSON.stringify(w.missing);
  if (silent && now === lastSig) return;
  lastSig = now;
  $("#h1").textContent = w.title;
  document.title = `${cust.full_name} – ${w.title} – ${when}`; // the PDF's file name
  const print = el("button", { type: "button", class: "btn secondary block noprint", id: "print" }, "הורדה כ-PDF / הדפסה");
  print.addEventListener("click", () => window.print());
  const flow = flowOf({ status: w.status, appts, agreements, diag: diagOn() });
  const top = [el("p", {}, el("a", { href: `/pages/customer.html?${q({ id: w.customer_id })}` }, cust.full_name), " · ", WO_STATUS[w.status] || w.status, " · ", when),
    w.address ? el("p", { class: "mut" }, w.address) : null,
    el("p", { class: "print-only" }, `${cust.full_name} · ${w.title} · ${when}`),
    sum.pending_total !== "0.00" ? el("p", { class: "tag", id: "waiting" }, `ממתין לתשובה של ${cust.full_name}`) : null].filter(Boolean);
  mountStage(content, { w, cust, flow, est: latestEstimate(agreements), appts, events, bill, agreements, changes, permissions, parts, again, top, bottom: [print], page: "job" });
}
