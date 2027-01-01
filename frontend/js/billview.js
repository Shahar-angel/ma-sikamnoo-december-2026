// ONE bill, the same single receipt in the job file, on the customer card and on the customer's page (the concept in docs/images/4-final-bill.png):
// the approved lines and VAT, the estimate's subtotal, each addition as one "+₪" line with a small grey sub-label ("בתוך החריגה", "אישרת ב-2.12", "ממתין לאישור"),
// ONE total, and the diagnosis visit on its own muted line. Every figure comes from the server's bill (bill.py); nothing is added here.
import { el } from "./dom.js";
import { ilDate, money, rate, row } from "./ui.js";

export const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
const line = (l) => row(`${KIND[l.kind] || l.kind}: ${l.description}`, l.amount === null ? "עוד לא ידוע" : money(l.amount));
const dm = (iso) => { const t = ilDate(new Date(iso)); return `${t.d}.${t.m}`; };
const sub = (text) => el("small", { class: "sub-label" }, text);

// customer=true: the words are the customer's ("אישרת"), else the professional's ("אושר")
// The job's table: the base rows; "תוספת" and, under it, each addition's rows (bold, in the addition colour); ONE VAT line; ONE total for the whole job.
export function billRows(bill, { customer = false } = {}) {
  const rows = bill.lines.map(line);
  const adds = bill.changes.filter((c) => c.basis !== "rejected");
  if (adds.length) {
    const wait = adds.some((c) => c.basis === "pending");
    rows.push(el("li", { class: "rrow addition addition-head" }, el("span", {}, "תוספת", wait ? sub("ממתין לאישור") : null), el("span", {})));
    for (const c of adds) {
      const why = c.basis === "pending" ? "ממתין לאישור" : c.basis === "within_overrun" ? "בתוך החריגה" : `${customer ? "אישרת" : "אושר"}${c.decided_at ? ` ב-${dm(c.decided_at)}` : ""}`;
      for (const [n, l] of (c.lines?.length ? c.lines : [{ kind: "other", description: c.description, amount: c.amount }]).entries())
        rows.push(el("li", { class: "rrow addition" }, el("span", {}, `${KIND[l.kind] || l.kind}: ${l.description}`, n ? null : sub(why)), el("span", {}, "+", l.amount === null ? "עוד לא ידוע" : money(l.amount))));
    }
  }
  for (const c of bill.changes.filter((x) => x.basis === "rejected")) rows.push(row(`${c.description} (לא אושרה, לא נכללת)`, el("span", {}, "לא נכלל: ", money(c.amount))));
  if (bill.vat_by_rate?.length) for (const v of bill.vat_by_rate) rows.push(row(`מע"מ ${rate(v.rate)}%`, money(v.amount))); // one line per rate: two rates are never shown as one
  else if (Number(bill.vat_total)) rows.push(row(`מע"מ ${rate(bill.vat?.rate || adds.find((c) => c.vat_rate)?.vat_rate)}%`, money(bill.vat_total)));
  if (Number(bill.pending_total)) rows.push(row("מזה ממתין לאישור הלקוח", money(bill.pending_total)), row("סך הכול אם יאושר", money(bill.grand_total), "total"));
  else rows.push(row("סה״כ לעבודה", money(bill.total), "total"));
  return rows;
}

// the diagnosis visit: its OWN small table (net, VAT, total), never added to the job's total
const feeTable = (f) => el("div", { class: "fee-table" }, el("h3", {}, "ביקור אבחון (חשבון נפרד)"),
  el("ul", { class: "receipt" }, row("עלות הביקור", money(f.net ?? f.amount)), f.vat_amount ? row(`מע"מ ${rate(f.vat_rate)}%`, money(f.vat_amount)) : null, row("סה״כ לביקור", money(f.amount), "total")));

// the receipt, the diagnosis visit table, what is still unknown; summary: the professional's own words under "פירוט נוסף מבעל המקצוע" (the customer's page)
export function billBlock(bill, { customer = false, summary = false } = {}) {
  return [hasBill(bill) ? el("ul", { class: "receipt" }, ...billRows(bill, { customer })) : null,
    bill.partial ? el("p", { class: "mut" }, "חלק מהסכומים עוד לא ידועים.") : null,
    bill.visit_fee ? feeTable(bill.visit_fee) : null,
    summary && bill.summary_text ? el("section", { class: "pro-note", "aria-labelledby": "pro-note-h" }, el("h3", { id: "pro-note-h" }, "פירוט נוסף מבעל המקצוע"), el("p", { class: "said" }, bill.summary_text)) : null].filter(Boolean);
}
export const billList = (bill, opts) => el("div", { class: "bill-block" }, ...billBlock(bill, opts));
// a bill with nothing approved and nothing pending has no calculation to show
export const hasBill = (bill) => !!(bill.lines.length || bill.changes.some((c) => c.basis !== "rejected"));
