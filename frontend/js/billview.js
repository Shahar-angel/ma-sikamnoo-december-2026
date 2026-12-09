// ONE bill, the same single receipt in the job file, on the customer card and on the customer's page (the concept in docs/images/4-final-bill.png):
// the approved lines and VAT, the estimate's subtotal, each addition as one "+₪" line with a small grey sub-label ("בתוך החריגה", "אישרת ב-2.12", "ממתין לאישור"),
// ONE total, and the diagnosis visit on its own muted line. Every figure comes from the server's bill (bill.py); nothing is added here.
import { el } from "./dom.js";
import { ilDate, money, row } from "./ui.js";

export const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
const line = (l) => row(`${KIND[l.kind] || l.kind}: ${l.description}`, l.amount === null ? "עוד לא ידוע" : money(l.amount));
const dm = (iso) => { const t = ilDate(new Date(iso)); return `${t.d}.${t.m}`; };
const sub = (text) => el("small", { class: "sub-label" }, text);

// customer=true: the words are the customer's ("אישרת"), else the professional's ("אושר")
export function billRows(bill, { customer = false } = {}) {
  const rows = bill.lines.map(line);
  if (bill.vat) rows.push(row(`מע"מ ${bill.vat.rate}%`, money(bill.vat.amount)));
  const adds = bill.changes.filter((c) => c.basis !== "rejected");
  if (adds.length && bill.lines.length) rows.push(row(customer ? "הערכה שאישרת" : "הערכה שאושרה", money(bill.estimate_total), "subtotal"));
  for (const c of bill.changes) {
    if (c.basis === "rejected") { rows.push(row(`${c.description} (לא אושרה, לא נכללת)`, el("span", {}, "לא נכלל: ", money(c.amount)))); continue; }
    const why = c.basis === "pending" ? "ממתין לאישור" : c.basis === "within_overrun" ? "בתוך החריגה" : `${customer ? "אישרת" : "אושר"}${c.decided_at ? ` ב-${dm(c.decided_at)}` : ""}`;
    rows.push(el("li", { class: "rrow addition" }, el("span", {}, c.description, sub(why)), el("span", {}, "+", money(c.amount))));
  }
  if (Number(bill.pending_total)) rows.push(row("מאושר עד עכשיו", money(bill.total)), row("ממתין לאישור הלקוח", money(bill.pending_total)), row("סך הכול אם יאושר", money(bill.grand_total), "total"));
  else rows.push(row("סה״כ לעבודה", money(bill.total), "total"));
  return rows;
}

// the receipt, the diagnosis visit (separate, muted), what is still unknown; summary: "מה נעשה:" with the professional's words (the customer's page)
export function billBlock(bill, { customer = false, summary = false } = {}) {
  return [hasBill(bill) ? el("ul", { class: "receipt" }, ...billRows(bill, { customer })) : null,
    bill.visit_fee ? el("p", { class: "fee-line" }, el("span", {}, "ביקור אבחון (בנפרד, לא מקוזז)", bill.visit_fee.vat_included ? " · כולל מע\"מ" : ""), el("b", {}, money(bill.visit_fee.amount))) : null,
    bill.partial ? el("p", { class: "mut" }, "חלק מהסכומים עוד לא ידועים.") : null,
    summary && bill.summary_text ? el("p", { class: "what-done" }, el("b", {}, "מה נעשה: "), bill.summary_text) : null].filter(Boolean);
}
export const billList = (bill, opts) => el("div", { class: "bill-block" }, ...billBlock(bill, opts));
// a bill with nothing approved and nothing pending has no calculation to show
export const hasBill = (bill) => !!(bill.lines.length || bill.changes.some((c) => c.basis !== "rejected"));
