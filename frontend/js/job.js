// job.html?id=: the job file. Itemised bill (server-built), summary, timeline, files. Every amount is the server's; the page never adds.
import { api } from "./api.js";
import { $, announce, el, put, stateBox } from "./dom.js";
import { boot, WO_STATUS, UUID, bdi, fmtD, fmtDT, guard, money, q, row } from "./ui.js";

const id = new URLSearchParams(location.search).get("id") || "";
const content = $("#content");
const BASIS = { approved: "אושר", within_overrun: "בתוך החריגה", rejected: "נדחה", pending: "ממתין ללקוח" };
const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
const EVENT = { initial_diagnosis: "אבחון", original_agreement: "הסכם", price_documentation: "מחיר", customer_communication: "שיחה עם הלקוח", new_finding: "ממצא חדש", change: "תוספת",
  approval: "אישור", file: "קובץ", work_progress: "התקדמות", completion_summary: "סיכום סיום", correction: "תיקון", system: "מערכת", appointment: "פגישה" };

if (boot("job")) {
  if (!UUID.test(id)) content.replaceChildren(stateBox("error", "העבודה לא נמצאה. חזרו לחיפוש."));
  else guard(content, load);
}

async function load() {
  const w = await api(`/work-orders/${id}`);
  const [bill, sum, ev, files, cust] = await Promise.all([api(`/work-orders/${id}/bill`), api(`/work-orders/${id}/summary`), api(`/work-orders/${id}/events?limit=100`),
    api(`/work-orders/${id}/attachments?limit=100`), api(`/customers/${w.customer_id}`)]);
  $("#h1").textContent = w.title;
  document.title = `${w.title} – ${cust.full_name} – מה סיכמנו`;

  const rows = [];
  for (const l of bill.lines) rows.push(row(`${KIND[l.kind] || l.kind}: ${l.description}`, l.amount === null ? "עוד לא ידוע" : money(l.amount)));
  if (bill.vat) rows.push(row(`מע"מ ${bill.vat.rate}%`, money(bill.vat.amount)));
  for (const c of bill.changes) rows.push(row(`${c.description} (${BASIS[c.basis] || c.basis})`, c.basis === "rejected" || c.basis === "pending" ? el("span", {}, "לא נכלל: ", money(c.amount)) : money(c.amount)));
  const bl = el("div", { class: "card", role: "group", "aria-labelledby": "bill-h" }, el("h2", { id: "bill-h" }, "חשבון"),
    rows.length ? el("ul", { class: "receipt" }, ...rows, row('סך הכול', money(bill.total), "total")) : el("p", { class: "mut" }, "עוד אין הסכם מאושר, ולכן אין חשבון."),
    bill.visit_fee ? el("p", {}, "ביקור אבחון, בנפרד: ", money(bill.visit_fee.amount), bill.visit_fee.vat_included ? " (כולל מע\"מ)" : "") : null,
    bill.partial ? el("p", { class: "mut" }, "חלק מהסכומים עוד לא ידועים.") : null,
    sum.pending_total !== "0.00" ? el("p", { class: "tag" }, "ממתין לאישור הלקוח: ", money(sum.pending_total)) : null);

  const timeline = ev.items.length ? el("ol", { class: "timeline", "aria-labelledby": "tl-h" }, ...ev.items.map((e) => el("li", {}, el("span", { class: "when" }, `${fmtDT(e.created_at)} · ${EVENT[e.event_type] || e.event_type}`), el("p", {}, e.description))))
    : el("p", { class: "mut" }, "עוד אין אירועים בציר הזמן.");
  const fileList = files.items.length ? el("ul", { class: "list" }, ...files.items.map((f) => fileItem(f))) : el("p", { class: "mut" }, "אין קבצים בעבודה הזו. הצגת קבצים בלבד: ההעלאה תגיע בסבב הבא.");

  put(content,
    el("p", {}, el("a", { href: `/pages/customer.html?${q({ id: w.customer_id })}` }, cust.full_name), " · ", WO_STATUS[w.status] || w.status, " · ", fmtD(w.completed_at || w.opened_at || w.created_at)),
    w.address ? el("p", { class: "mut" }, w.address) : null,
    bl,
    bill.summary_text ? el("div", { class: "card", role: "group", "aria-labelledby": "sum-h" }, el("h2", { id: "sum-h" }, "סיכום העבודה"), el("p", {}, bill.summary_text)) : null,
    el("h2", { id: "tl-h" }, "ציר זמן"), timeline,
    el("h2", { id: "files-h" }, "קבצים"), fileList,
    (() => { const b = el("button", { type: "button", class: "btn secondary block noprint" }, "להדפסה / PDF"); b.addEventListener("click", () => window.print()); return b; })());
}

function fileItem(f) {
  const slot = el("span", {});
  const btn = el("button", { type: "button", class: "link" }, "קבלת קישור לפתיחה");
  btn.addEventListener("click", async () => {
    btn.setAttribute("aria-disabled", "true");
    try {
      const { url } = await api(`/attachments/${f.id}/url`);
      const a = el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, "פתיחת הקובץ (בלשונית חדשה)");
      slot.replaceChildren(a); a.focus();
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); btn.removeAttribute("aria-disabled"); }
  });
  slot.append(btn);
  return el("li", {}, el("div", { class: "item" }, el("span", { class: "name" }, f.file_name), el("span", { class: "sub" }, `${f.file_type} · ${fmtD(f.created_at)}`), slot));
}
