import assert from "node:assert/strict";
import { LABEL, VISIT_KIND, grp, fullText, msgAddition, msgCompletion, msgEstimate, msgOpened, msgReschedule, msgStarted, msgVisit, wrapText } from "../js/messages.js";

const prof = { full_name: "יוסי בדוי", business_name: "אינסטלציה בדויה", phone: "050-000-0000" };
const URL = "https://example.test/portal.html#abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG";
const bill = { lines: [{ kind: "labor", description: "צינור", amount: "300.00" }], vat: { rate: "18.00", amount: "54.00" }, vat_total: "108.00", visit_fee: { net: "100.00", vat_rate: "18.00", vat_amount: "18.00", amount: "118.00" }, estimate_total: "354.00", total: "708.00", grand_total: "708.00", summary_text: "החלפתי צינור וברז",
  changes: [{ basis: "approved", vat_rate: "18.00", lines: [{ kind: "part", description: "ברז", amount: "200.00" }, { kind: "labor", description: "עבודה", amount: "100.00" }] }] };
const at = "2026-12-20T08:00:00Z", at2 = "2026-12-21T10:30:00Z";
const all = {
  opened: msgOpened({ title: "נזילה", said: "נזילה בכיור", address: "הגפן 5", visit: { kind: "diagnosis", starts_at: at }, items: [{ kind: "labor", description: "עבודה", amount: "300.00" }], total: "354.00" }),
  visit: msgVisit({ kind: "work", starts_at: at, address: "הגפן 5" }),
  estimate: msgEstimate({ items: bill.lines, vat_rate: "18.00", vat_amount: "54.00", total: "354.00" }),
  started: msgStarted({ bill }),
  addition: msgAddition({ items: [{ kind: "part", description: "ברז", amount: "200.00" }, { kind: "labor", description: "עבודה", amount: "100.00" }], gross: "354.00", vat_rate: "18.00", vat_amount: "54.00", grand_total: "708.00" }),
  estimateVisit: msgEstimate({ items: bill.lines, vat_rate: "18.00", vat_amount: "54.00", total: "354.00", visit: { starts_at: at } }),
  estimateNow: msgEstimate({ items: bill.lines, total: "354.00", now: true }),
  additionApproved: msgAddition({ items: [{ kind: "part", description: "ברז", amount: "200.00" }], gross: "236.00", approved: true }),
  reschedule: msgReschedule({ kind: "work", oldAt: at, newAt: at2 }),
  completion: msgCompletion({ bill, title: "נזילה" }),
};
const full = (k) => { const m = all[k](prof); return wrapText(m.body, "נועה", prof, `${m.label}\n${URL}`); };

// the link is alone on its own line, the LAST line, with nothing touching it
for (const k of Object.keys(all)) {
  const t = full(k), lines = t.split("\n");
  assert.equal(lines.at(-1), URL, `${k}: the URL alone on the last line`);
  assert.equal(t.split(URL).length, 2, `${k}: the URL once`);
  assert.match(lines.at(-2), /:$/, `${k}: a label line right before it`);
  assert.ok(!/[\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(t), `${k}: no bidi marks`);
  assert.ok(t.startsWith("שלום נועה, כאן יוסי בדוי מאינסטלציה בדויה."), `${k}: the wrap`);
  assert.ok(t.includes("טלפון: 050-000-0000") && t.indexOf("טלפון:") < t.indexOf(URL), `${k}: the phone before the link`);
}
// each says what is new
assert.ok(full("opened").includes("נפתחה עבודה") && full("opened").includes("הצעת מחיר") && full("opened").includes("₪354"));
assert.ok(full("visit").includes("קבענו ביקור לעבודה") && full("visit").includes("הגפן 5") && !full("visit").includes("אבחון"));
assert.ok(msgVisit({ kind: "diagnosis", starts_at: at })(prof).body.includes("ביקור אבחון"));
assert.ok(full("estimate").includes("סך הכול ₪354") && full("estimate").includes("צינור"));
assert.ok(full("started").includes("התחלנו את העבודה") && full("started").includes("מאז האישור נוספו תוספות"));
assert.ok(msgStarted({ bill: { ...bill, changes: [] } })(prof).body.includes("לא השתנה דבר"));
const add = full("addition");
assert.ok(add.includes("ברז") && add.includes("₪200") && add.includes("₪100") && add.includes("₪354") && add.includes("₪708") && !add.includes("צינור") && !add.includes("₪300"), "only the addition and the new total");
assert.ok(full("reschedule").includes("המועד הקודם") && full("reschedule").includes("המועד החדש") && full("reschedule").includes("שינינו את מועד"));
const done = full("completion");
assert.ok(done.includes("חשבון סופי") && done.indexOf("החלפתי צינור וברז") < done.indexOf("הפירוט:") && done.includes("₪708"), "final bill, summary before the bill");
assert.ok(done.includes("פירוט נוסף מבעל המקצוע:") && !done.includes("מה עשינו"), "the professional's words under their own heading");
assert.ok(done.indexOf("תוספת:") > done.indexOf("צינור") && done.indexOf("תוספת:") < done.indexOf("מע\"מ 18%") && done.indexOf("מע\"מ 18%") < done.indexOf("סך הכול לתשלום: ₪708"), "base rows, תוספת, VAT, one total");
assert.ok(done.indexOf("ביקור אבחון (חשבון נפרד):") > done.indexOf("סך הכול לתשלום") && done.includes("סך הכול לביקור ₪118") && done.includes("מע\"מ 18%: ₪18"), "the diagnosis visit is a separate bill with its own VAT");
assert.ok(full("estimateVisit").includes("ביקור לעבודה נקבע") && full("estimateNow").includes("מטפלים בזה כבר עכשיו"));
assert.ok(done.includes("יוסי בדוי: עבורנו זו זכות לתת לך שירות. נשמח לעמוד לרשותך שוב."), "the warm closing with the name");
for (const k of ["opened", "estimate", "addition"]) assert.ok(!full(k).includes("חשבון סופי"), `${k} is not a final bill`);
// an empty profile never breaks the sentence
assert.equal(wrapText("שלום", "דנה", null, `x\n${URL}`).split("\n").at(-1), URL);
// the kind follows the stage: a work visit never says "אבחון", a diagnosis visit says its own price
const dv = msgVisit({ kind: "diagnosis", starts_at: at, fee_total: "118.00", add_vat: true })(prof).body;
assert.ok(dv.includes("קבענו ביקור אבחון") && dv.includes("עלות הביקור: ₪118 כולל מע\"מ"), "the diagnosis visit message carries its fee");
assert.ok(!msgVisit({ kind: "diagnosis", starts_at: at })(prof).body.includes("עלות"), "a free visit says no price");
assert.ok(!msgVisit({ kind: "work", starts_at: at, fee_total: "118.00" })(prof).body.includes("עלות"), "a work visit never carries a diagnosis fee");
assert.ok(msgReschedule({ kind: "work", oldAt: at, newAt: at2 })(prof).body.includes("שינינו את מועד הביקור לעבודה"));
assert.ok(msgOpened({ title: "נזילה", visit: { kind: "diagnosis", starts_at: at, fee_total: "59.00", add_vat: false } })(prof).body.includes("עלות הביקור: ₪59"));
// G-24: an opening with an estimate and no visit asks the customer to approve, not to answer a visit
assert.equal(msgOpened({ title: "נזילה", items: [{ kind: "labor", description: "עבודה", amount: "300.00" }], total: "300.00" })(prof).label, LABEL.approve);
assert.equal(msgOpened({ title: "נזילה", visit: { kind: "diagnosis", starts_at: at } })(prof).label, LABEL.visit);
// G-01: thousands are grouped, in the screens and in the messages
assert.deepEqual(["12360.00", "1234567", "999", "-1500.5", "0.00", "1000"].map(grp), ["12,360.00", "1,234,567", "999", "-1,500.5", "0.00", "1,000"]);
assert.ok(msgEstimate({ items: [{ kind: "labor", description: "עבודה", amount: "10000.00" }], total: "12360.00", total_amount: "12360.00" })(prof).body.includes("₪12,360"));
// G-33: one wording for the two visits
assert.deepEqual(VISIT_KIND, { diagnosis: "ביקור אבחון", work: "ביקור לעבודה" });
console.log("messages.test: passed");
