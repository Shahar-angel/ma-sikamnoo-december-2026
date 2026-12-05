// job.html?id=: the summary of one job: what was done, what was agreed (itemised bill from the server), the visit separately, and the story in order.
// Every amount is the server's; the page never adds. Files are not shown until there is an upload route (then they return here).
import { api } from "./api.js";
import { $, el, put, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { jobParts, printOpen } from "./jobview.js";
import { visitSheet } from "./visit.js";
import { boot, WO_STATUS, UUID, fmtD, guard, q } from "./ui.js";

const id = new URLSearchParams(location.search).get("id") || "";
const content = $("#content");

if (boot("job")) {
  voiceOn("job");
  printOpen();
  if (!UUID.test(id)) content.replaceChildren(stateBox("error", "העבודה לא נמצאה. חזרו לחיפוש."));
  else guard(content, load);
}

async function load() {
  const w = await api(`/work-orders/${id}`);
  const cust = await api(`/customers/${w.customer_id}`);
  const when = fmtD(w.completed_at || w.opened_at || w.created_at);
  const { parts, bill } = await jobParts(w, { open: true });
  $("#h1").textContent = w.title;
  document.title = `${cust.full_name} – ${w.title} – ${when}`; // the PDF's file name
  const print = el("button", { type: "button", class: "btn secondary block noprint", id: "print" }, "הורדה כ-PDF / הדפסה");
  print.addEventListener("click", () => window.print());
  const set = el("button", { type: "button", class: "btn secondary block noprint", id: "set-visit" }, "קביעת ביקור");
  set.addEventListener("click", () => visitSheet({ woId: w.id, phone: cust.phone, name: cust.full_name, address: w.address || cust.address, opener: set, saved: () => guard(content, load) }));
  put(content,
    el("p", {}, el("a", { href: `/pages/customer.html?${q({ id: w.customer_id })}` }, cust.full_name), " · ", WO_STATUS[w.status] || w.status, " · ", when),
    w.address ? el("p", { class: "mut" }, w.address) : null,
    el("p", { class: "print-only" }, `${cust.full_name} · ${w.title} · ${when}`),
    ...parts, ["completed", "closed"].includes(w.status) ? null : set, print);
  void bill;
}
