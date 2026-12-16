// Every WhatsApp message to a customer, one function per event. Pure (no page, no network), so a test can read every message.
// A builder takes what is NEW for that event and returns (prof) => { body, label }; sendWa adds the greeting, the professional's phone and, last,
// the label line and the portal link ALONE on its own line (WhatsApp makes a bare https line tappable; no text, punctuation or marks touch it).
const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
export const VISIT_KIND = { diagnosis: "ביקור אבחון", work: "ביקור לעבודה" }; // the one wording of the two visits, used by every screen and message
const VISIT = VISIT_KIND;
const dtf = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const when = (iso) => dtf.format(new Date(iso)).replace(",", " ב-").replace(/\s+/g, " ");
export const grp = (v) => String(v).replace(/^-?\d+/, (i) => i.replace(/\B(?=(\d{3})+(?!\d))/g, ",")); // 12360.00 -> 12,360.00 (he-IL grouping, no float)
const sh = (v) => `₪${grp(String(v).replace(/\.00$/, ""))}`;
const lineOf = (i) => `• ${KIND[i.kind] || i.kind}: ${i.description} ${i.amount === null || i.amount === undefined ? "(עוד לא ידוע)" : sh(i.amount)}`;
const itemLines = (items) => (items || []).map(lineOf);
const vatLine = (rate, amount) => (amount && Number(amount) ? `מע"מ ${String(rate).replace(/\.00$/, "")}%: ${sh(amount)}` : null);
// the diagnosis visit's own price, said before the customer answers (it is also on the customer's page, in the visit card)
const feeLine = (v) => (v && v.kind === "diagnosis" && v.fee_total && Number(v.fee_total) ? `עלות הביקור: ${sh(v.fee_total)}${v.add_vat ? " כולל מע\"מ" : ""}, בנפרד ממחיר העבודה.` : null);
const text = (...parts) => parts.flat().filter((x) => x !== null && x !== undefined && x !== "").join("\n");

export const LABEL = { approve: "לצפייה ולאישור:", view: "לצפייה:", visit: "לאישור, לבקשת מועד אחר או לדחייה:", answer: "לאישור המועד החדש או לבקשת מועד אחר:", final: "איך היה השירות? לחשבון המלא ולכתיבת משוב:" };

// The greeting and the professional's phone around a body; the label and the link, alone, close the message.
export function wrapText(body, customer, p, tail = "") {
  const name = (p?.full_name || "").trim(), biz = (p?.business_name || "").trim(), phone = (p?.phone || "").trim();
  const who = name ? ` כאן ${name}${biz ? ` מ${/^[A-Za-z0-9]/.test(biz) ? "-" : ""}${biz}` : ""}.` : "";
  return `שלום ${customer},${who}${/\n/.test(body) ? "\n" : " "}${body}${phone ? `\nטלפון: ${phone}` : ""}${tail ? `\n\n${tail}` : ""}`;
}
export const compose = (m, url) => `${m.label}\n${url}`;

// ---- the events ----
// a job was opened: what was agreed, the estimate when there is one, the visit when there is one
export const msgOpened = ({ title, said, address, visit, items = [], total, approved = false }) => () => ({
  body: text("נפתחה עבודה: " + title + (address ? `, ${address}` : "") + ".", said && said !== title ? `מה סוכם: ${said}` : null,
    visit ? `${VISIT[visit.kind] || "ביקור"} נקבע ל-${when(visit.starts_at)}.` : null, feeLine(visit),
    items.length ? [approved ? "הצעת המחיר המאושרת:" : "הצעת מחיר:", ...itemLines(items), total ? `סך הכול ${sh(total)}` : null] : null),
  label: visit ? LABEL.visit : LABEL.approve }); // the link label follows what the customer is asked to do: no visit, an estimate only: approve it

// a visit was set: diagnosis or work, date, time and address
export const msgVisit = ({ kind, starts_at, address, fee_total, add_vat }) => () => ({
  body: text(`קבענו ${VISIT[kind] || "ביקור"} ב-${when(starts_at)}${address ? `, ${address}` : ""}.`, feeLine({ kind, fee_total, add_vat })), label: LABEL.visit });

// an estimate went out for approval: the items and the total
// visit: a treatment visit set together with the estimate; now: the professional treats it in the same visit; revised: the customer rejected an earlier estimate
export const msgEstimate = ({ items, vat_rate, vat_amount, total, total_amount, has_unknown, visit = null, now = false, revised = false }) => () => ({
  body: text(revised ? "שלחנו לך הצעת מחיר מעודכנת:" : "שלחנו לך הצעת מחיר:", ...itemLines(items), vatLine(vat_rate, vat_amount), `סך הכול ${sh(total ?? total_amount)}`, has_unknown ? "(חלק מהסכומים עוד לא ידועים)" : null,
    visit ? `${VISIT.work} נקבע ל-${when(visit.starts_at)}.` : null, now ? "אנחנו מטפלים בזה כבר עכשיו, בכפוף לאישור ההצעה." : null), label: LABEL.approve });

// the work started: a short summary of the approved estimate, and whether anything changed since
export const msgStarted = ({ bill }) => () => {
  const adds = (bill?.changes || []).filter((c) => c.basis !== "rejected");
  return { body: text("התחלנו את העבודה.",
    bill?.lines?.length ? ["סיכום ההצעה שאושרה:", ...itemLines(bill.lines), `סך הכול ${sh(bill.estimate_total ?? bill.total)}`] : null,
    !adds.length ? "לא השתנה דבר מאז האישור." : `מאז האישור נוספו תוספות. הסך הכול המעודכן: ${sh(bill.grand_total)}.`), label: LABEL.view };
};

// an addition: ONLY the new items and amounts, then the updated total
export const msgAddition = ({ items, description, vat_rate, vat_amount, gross, grand_total, approved = false }) => () => ({
  body: text(approved ? "עדכנו תוספת לעבודה, בתוך החריגה המוסכמת." : "יש תוספת לעבודה שממתינה לאישור שלך.", "מה נוסף:",
    items?.length ? itemLines(items) : [`• ${description} ${sh(gross)}`], vatLine(vat_rate, vat_amount), `סך התוספת: ${sh(gross)}`, grand_total ? `הסך הכול המעודכן: ${sh(grand_total)}` : null),
  label: approved ? LABEL.view : LABEL.approve });

// a visit moved: the old time, the new one, and a request to approve
export const msgReschedule = ({ kind, oldAt, newAt, address }) => () => ({
  body: text(`שינינו את מועד ה${VISIT[kind] || "ביקור"}.`, oldAt ? `המועד הקודם: ${when(oldAt)}` : null, `המועד החדש: ${when(newAt)}${address ? `, ${address}` : ""}`, "נשמח שתאשרו את המועד החדש."), label: LABEL.answer });

// the end: "חשבון סופי": the professional's own words first, then the one bill (base lines, "תוספת" with its lines, VAT, ONE total), the paid diagnosis visit as a separate small bill, a warm closing
export const msgCompletion = ({ bill, title }) => (prof) => {
  const name = (prof?.full_name || prof?.business_name || "").trim();
  const adds = (bill?.changes || []).filter((c) => c.basis === "approved" || c.basis === "within_overrun");
  const f = bill?.visit_fee;
  return { body: text(`חשבון סופי${title ? ` - ${title}` : ""}`, bill?.summary_text ? ["", "פירוט נוסף מבעל המקצוע:", bill.summary_text] : null, "", "הפירוט:",
    itemLines(bill?.lines), adds.length ? ["תוספת:", ...adds.map((c) => itemLines(c.lines))] : null, vatLine(bill?.vat?.rate || adds.find((c) => c.vat_rate)?.vat_rate, bill?.vat_total), `סך הכול לתשלום: ${sh(bill?.grand_total ?? bill?.total)}`,
    f ? ["", "ביקור אבחון (חשבון נפרד):", `עלות ${sh(f.net)}`, vatLine(f.vat_rate, f.vat_amount), `סך הכול לביקור ${sh(f.amount)}`] : null, "",
    `${name ? `${name}: ` : ""}עבורנו זו זכות לתת לך שירות. נשמח לעמוד לרשותך שוב.`), label: LABEL.final };
};

// the whole text of a message as it is sent (greeting, body, the professional's phone, the label and the link ALONE on the last line): sendWa and the test use this one function
export const fullText = (m, customer, prof, url) => wrapText(m.body, customer, prof, compose(m, url));
