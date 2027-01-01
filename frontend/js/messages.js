// Every WhatsApp message to a customer, one function per event. Pure (no page, no network), so a test can read every message.
// A builder takes what is NEW for that event and returns (prof) => { body, label }; sendWa adds the greeting, the professional's phone and, last,
// the label line and the portal link ALONE on its own line (WhatsApp makes a bare https line tappable; no text, punctuation or marks touch it).
const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
export const VISIT_KIND = { diagnosis: "ביקור אבחון", work: "ביקור לעבודה" }; // the one wording of the two visits, used by every screen and message
const VISIT = VISIT_KIND;
const dtf = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const wd = new Intl.DateTimeFormat("he-IL", { timeZone: "Asia/Jerusalem", weekday: "long" });
export const when = (iso) => `${wd.format(new Date(iso))}, ${dtf.format(new Date(iso)).replace(/,\s*/, " ב-").replace(/\s+/g, " ")}`;
export const rate = (v) => String(v).replace(/\.00$/, ""); // 18.00 -> 18, 590.00 -> 590; agorot stay
export const grp = (v) => rate(v).replace(/^-?\d+/, (i) => i.replace(/\B(?=(\d{3})+(?!\d))/g, ",")); // 12360.00 -> 12,360.00 (he-IL grouping, no float)
export const sh = (v) => `₪${grp(v)}`;
const unknown = (v) => v === null || v === undefined;
const itemRow = (i) => [`${KIND[i.kind] || i.kind}: ${i.description}`, unknown(i.amount) ? "עוד לא ידוע" : sh(i.amount)];
const lineOf = (i) => `• ${itemRow(i).join(" – ")}`;
const itemLines = (items) => (items || []).map(lineOf);
const pct = (r) => (unknown(r) ? "" : ` ${rate(r)}%`);
const vatLine = (rate, amount) => (amount && Number(amount) ? `מע"מ${pct(rate)}: ${sh(amount)}` : null);
const cents = (v) => Math.round(Number(v) * 100); // display only: the stored figures are the database's
const plus = (a, b) => ((cents(a) + cents(b)) / 100).toFixed(2);
const text = (...parts) => parts.flat().filter((x) => x !== null && x !== undefined && x !== "").join("\n");

// ---- WHAT IS ASKED TO BE APPROVED: one source for the customer's page and for the WhatsApp message, the same words in the same order ----
// type: "agreement" | "change_request" | "permission" | "appointment". it: the record, as the professional's or the customer's routes return it.
// ctx: { approved: the sum approved so far (additions), address: the job's address (visits) }.
// -> { title, lead: [text], items: [[label, value]], sums: [[label, value]], total: [label, value] | null, after: [[label, value]], notes: [text] }
export function approval(type, it, ctx = {}) {
  const out = { title: "", lead: [], items: [], sums: [], total: null, after: [], notes: [] };
  const money = () => {
    out.items = (it.items || []).map(itemRow);
    if (it.vat_amount && Number(it.vat_amount)) {
      if (!unknown(it.subtotal)) out.sums.push(["לפני מע\"מ", sh(it.subtotal)]);
      out.sums.push([`מע"מ${pct(it.vat_rate)}`, sh(it.vat_amount)]);
    }
  };
  if (type === "agreement") {
    out.title = it.revised ? "הצעת מחיר מעודכנת" : "הצעת מחיר";
    money();
    if (!it.items?.length && it.terms) out.lead.push(it.terms);
    out.total = [it.is_estimate ? "סך הכול (הערכה)" : "סך הכול", sh(it.total_amount ?? it.total)];
    if (it.has_unknown) out.notes.push("חלק מהסכומים עוד לא ידועים, והם לא נכללים בסכום.");
    if (it.overrun_cap) out.notes.push(`ייתכן שינוי עד ${sh(it.overrun_cap)} בלי אישור נוסף`);
  } else if (type === "change_request") {
    const amount = it.additional_amount ?? it.gross;
    out.title = "תוספת לעבודה";
    if (it.description) out.lead.push(it.description);
    money();
    out.total = ["סך התוספת", sh(amount)];
    if (it.additional_time) out.after.push(["זמן נוסף", it.additional_time]);
    if (!unknown(ctx.approved)) out.after.push(["אושר עד עכשיו", sh(ctx.approved)], ["סך הכול אם תאשרו", sh(plus(ctx.approved, amount))]);
  } else if (type === "permission") {
    out.title = "אישור מראש לעבודה נוספת";
    out.sums.push(["על מה", it.permitted_scope]);
    if (it.conditions) out.sums.push(["תנאים", it.conditions]);
    if (it.valid_until) out.sums.push(["בתוקף עד", when(it.valid_until)]);
    out.total = ["עד סכום של", sh(it.maximum_amount)];
  } else {
    out.title = VISIT[it.kind] || "ביקור";
    out.sums.push(["מועד", when(it.starts_at)]);
    const address = it.location || it.address || ctx.address;
    if (address) out.sums.push(["כתובת", address]);
    if (it.kind === "diagnosis") { // the price is said BEFORE the customer answers
      const fee = it.fee ? it.fee.total : it.fee_total, vat = it.fee ? Number(it.fee.vat_rate) > 0 : it.add_vat;
      out.sums.push(["עלות הביקור", fee && Number(fee) ? `${sh(fee)}${vat ? " כולל מע\"מ" : ""}, בנפרד ממחיר העבודה` : "בלי תשלום"]);
    }
  }
  return out;
}

// one of the above as a block of a WhatsApp message: a *bold* heading and total, the items as bullets, short lines
const block = (p, title = p.title) => text(`*${title}*`, p.lead) + "\n" + [
  p.items.map((r) => `• ${r.join(" – ")}`).join("\n"),
  text(p.sums.map((r) => r.join(": ")), p.total ? `*${p.total.join(": ")}*` : null, p.after.map((r) => r.join(": "))),
  p.notes.join("\n"),
].filter(Boolean).join("\n\n");
const blocks = (...b) => `\n${b.filter(Boolean).join("\n\n")}\n`;

// The one request (GET /portal's "request" on the page; GET /work-orders/{id}/request for the message): everything that waits, visit first.
export const requestNote = "הצעת המחיר תישלח אחרי ביקור האבחון.";
const LIST = { appointment: "appointments", agreement: "agreements", change_request: "changes", permission: "permissions" };
// source: the portal's view (parts name records there) or null (the parts carry their own content, as the professional's route returns them)
export function requestParts(req, source = null) {
  const approved = source ? source.bill?.total : req.agreed_total;
  return req.parts.map((x) => {
    const it = source ? source[LIST[x.type]].find((r) => r.id === x.id) : x;
    const alone = !req.parts.some((p) => p.type === "agreement"); // "approved so far" means nothing next to a new estimate
    return { type: x.type, id: x.id, p: approval(x.type, it, { approved: alone && x.type === "change_request" ? approved : null, address: source?.work_order?.address ?? req.address }) };
  });
}

export const ONE_PRESS = "לאישור או דחייה, לחיצה אחת:";
export const LABEL = { approve: ONE_PRESS, view: "לצפייה:", final: "איך היה השירות? לחשבון המלא ולכתיבת משוב:" };

// The greeting and the professional's phone around a body; the label and the link, alone, close the message.
export function wrapText(body, customer, p, tail = "") {
  const name = (p?.full_name || "").trim(), biz = (p?.business_name || "").trim(), phone = (p?.phone || "").trim();
  const who = name ? ` כאן ${name}${biz ? ` מ${/^[A-Za-z0-9]/.test(biz) ? "-" : ""}${biz}` : ""}.` : "";
  return `שלום ${customer},${who}${/\n/.test(body) ? "\n" : " "}${body}${phone ? `\nטלפון: ${phone}` : ""}${tail ? `\n\n${tail}` : ""}`;
}
export const compose = (m, url) => `${m.label}\n${url}`;
// the optional invitation to the customer's app: after the approval link in the first message, and on its own from the customer's card
export const inviteLines = (url) => `רוצים לראות הכול במקום אחד? אפשר להצטרף לאפליקציה (לא חובה):\n${url}`;

// ---- the events ----
// A message that asks for an approval says everything that waits, not only what was just done: sendWa passes the server's request through here.
// m.intro is the builder's own opening line (a new job, a moved visit). Nothing waiting (a short delay keeps the approval): nothing to press.
export function withRequest(m, req) {
  if (m.label !== LABEL.approve) return m;
  if (!req.parts.length) return { ...m, label: LABEL.view };
  return { ...m, body: blocks(m.intro, ...requestParts(req).map(({ p }) => block(p)), req.estimate_after_diagnosis ? requestNote : null) };
}

// a job was opened: the visit when there is one, the estimate when it is sent with it
export const msgOpened = ({ title, address, visit, estimate }) => () => {
  const intro = `נפתחה עבודה: ${title}${address ? `, ${address}` : ""}`;
  return { body: blocks(intro, visit ? block(approval("appointment", visit, { address })) : null, estimate ? block(approval("agreement", estimate)) : null), intro, label: LABEL.approve, hasJob: true };
};

// a visit was set: diagnosis or work, date, time, address and the visit's price
export const msgVisit = (a) => () => ({ body: blocks(block(approval("appointment", a))), label: LABEL.approve });

// an estimate went out for approval
// visit: a treatment visit set together with the estimate; now: the professional treats it in the same visit; revised: the customer rejected an earlier estimate
const NOW_NOTE = "אנחנו מטפלים בזה כבר עכשיו, בכפוף לאישור ההצעה.";
export const msgEstimate = ({ visit = null, now = false, ...a }) => () => ({
  body: blocks(block(approval("agreement", a)), visit ? block(approval("appointment", { kind: "work", ...visit })) : null, now ? NOW_NOTE : null),
  intro: now ? NOW_NOTE : null, label: LABEL.approve });

// the work started: a short summary of the approved estimate, and whether anything changed since
export const msgStarted = ({ bill }) => () => {
  const adds = (bill?.changes || []).filter((c) => c.basis !== "rejected");
  return { body: text("התחלנו את העבודה.",
    bill?.lines?.length ? ["סיכום ההצעה שאושרה:", ...itemLines(bill.lines), `סך הכול ${sh(bill.estimate_total ?? bill.total)}`] : null,
    !adds.length ? "לא השתנה דבר מאז האישור." : `מאז האישור נוספו תוספות. הסך הכול המעודכן: ${sh(bill.grand_total)}.`), label: LABEL.view };
};

// an addition: ONLY the new items and amounts, then what was approved before and the updated total. approved: added inside the agreed overrun (nothing to press)
export const msgAddition = ({ approved = false, approved_total, grand_total, ...c }) => () => {
  const amount = c.additional_amount ?? c.gross;
  const before = approved ? null : approved_total ?? (grand_total ? plus(grand_total, -amount) : null);
  const p = approval("change_request", c, { approved: before });
  if (approved && grand_total) p.after.push(["הסך הכול המעודכן", sh(grand_total)]);
  return { body: blocks(approved ? "עדכנו תוספת לעבודה, בתוך החריגה המוסכמת." : null, block(p)), label: approved ? LABEL.view : LABEL.approve };
};

// an approval in advance, up to a sum
export const msgPermission = (p) => () => ({ body: blocks(block(approval("permission", p))), label: LABEL.approve });

// "שליחה שוב" from a card: no words of its own, the message is whatever waits now (sendWa adds it)
export const msgAgain = () => ({ body: "", label: LABEL.approve });

// a visit moved: the new time in full, with the old one above it
export const msgReschedule = ({ oldAt, newAt, ...a }) => () => {
  const p = approval("appointment", { ...a, starts_at: newAt });
  const intro = `שינינו את מועד ה${VISIT[a.kind] || "ביקור"}.${oldAt ? `\nהמועד הקודם: ${when(oldAt)}` : ""}`;
  return { body: blocks(intro, block(p, "המועד החדש")), intro, label: LABEL.approve };
};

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

// wa.me carries the whole message in its address. shortcut: 7,000 encoded characters (a Hebrew letter is 6) is a cautious limit, not a documented one of WhatsApp; raise it if long lists get cut needlessly.
export const MAX_ENCODED = 7000;
// Too long: items leave from the end ("ועוד N פריטים"), then the longest free text is cut. The totals, the label and the link are never touched.
function fit(body, render) {
  let lines = body.split("\n"), cut = 0, out = render(body);
  while (encodeURIComponent(out).length > MAX_ENCODED) {
    const items = lines.flatMap((l, i) => (l.startsWith("• ") ? [i] : []));
    if (items.length > 1) { lines.splice(items.at(-1), 1); cut++; }
    else {
      const i = lines.reduce((best, l, n) => (!l.startsWith("*") && l.length > (lines[best]?.length || 0) ? n : best), -1);
      if (i < 0 || lines[i].length < 40) break;
      lines[i] = `${Array.from(lines[i]).slice(0, Math.floor(Array.from(lines[i]).length / 2)).join("")}…`;
    }
    const last = lines.findLastIndex((l) => l.startsWith("• "));
    out = render((cut && last >= 0 ? lines.toSpliced(last + 1, 0, `ועוד ${cut} פריטים, כולם בקישור`) : lines).join("\n"));
  }
  return out;
}

// the whole text of a message as it is sent (greeting, the job, body, the professional's phone, the label and the link ALONE on the last line): sendWa and the test use this one function
// job: { title, address } of the work order; said on every message that asks for an approval, as the customer's page says it
export const fullText = (m, customer, prof, url, job, invite = null) => {
  const head = job?.title && m.label === LABEL.approve && !m.hasJob ? `\nעבודה: ${[job.title, job.address].filter(Boolean).join(" · ")}\n` : "";
  const tail = invite ? `${compose(m, url)}\n\n${inviteLines(invite)}` : compose(m, url);
  return fit(head + m.body, (b) => wrapText(b, customer, prof, tail));
};
