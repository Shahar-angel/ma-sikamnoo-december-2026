// The owner's final batch, the parts that are pure: website and e-mail rules, the "מעודכנת" wording, and the words that must not come back.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { isEmail, normUrl, safeHref } from "../js/profilefields.js";
import { msgEstimate } from "../js/messages.js";

// website: "example.co.il" is accepted as typed, only http(s) with a dotted host is a link
assert.equal(normUrl("example.co.il"), "https://example.co.il");
assert.equal(normUrl("  http://shop.example.com/a?b=1 "), "http://shop.example.com/a?b=1");
assert.equal(normUrl(""), null);
assert.equal(normUrl(null), null);
for (const bad of ["javascript:alert(1)", "javascript:alert(1).x", "data:text/html,x", "mailto:a@b.co", "ftp://a.co", "https://a b.co", "nodot", "https://x.co/<b>", "https://user@evil.co", "https://a.co/" + "x".repeat(200)]) assert.equal(normUrl(bad), undefined, bad);
for (const bad of ["https://a..co", "https://.a.co", "https://" + "a".repeat(190)]) assert.equal(normUrl(bad), undefined, bad);
assert.equal(safeHref("https://a.b.c.co:8080/x?y#z"), "https://a.b.c.co:8080/x?y#z");
assert.equal(safeHref("https://example.co.il"), "https://example.co.il");
for (const bad of ["javascript:alert(1)", "data:x", "//evil.co", "https://a b.co", null, undefined, 5]) assert.equal(safeHref(bad), null, String(bad));

// e-mail: Latin only
for (const ok of ["a@b.co", "shahar@gmail.com", "first.last+tag@sub.example.co.il"]) assert.equal(isEmail(ok), true, ok);
for (const bad of ["דנה@gmail.com", "a@דוגמה.co", "a@b", "a b@c.co", "<x>@y.co", "", null]) assert.equal(isEmail(bad), false, String(bad));

// a new estimate after a rejection says so
const items = [{ kind: "labor", description: "עבודה", amount: "300.00" }];
const first = msgEstimate({ items, total: "354.00" })({}).body, again = msgEstimate({ items, total: "354.00", revised: true })({}).body;
assert.ok(first.includes("*הצעת מחיר*") && !first.includes("מעודכנת"));
assert.ok(again.includes("*הצעת מחיר מעודכנת*") && again.includes("*סך הכול: ₪354*"));

// words that must not come back, and the wording that replaces them
const js = readdirSync(join(import.meta.dirname, "../js")).map((f) => [f, readFileSync(join(import.meta.dirname, "../js", f), "utf8")]);
for (const [f, t] of js) assert.ok(!t.includes("עכשיו תורך"), `${f}: "עכשיו תורך" is not professional`);
assert.ok(js.find(([f]) => f === "portal.js")[1].includes("ממתין לתשובתך"));
// there is no agent in this product: no page, script, message or server text may mention one
for (const dir of ["../js", "../pages", "..", "../../backend/app", "../../demo"]) {
  for (const f of readdirSync(join(import.meta.dirname, dir), { recursive: dir !== "..", withFileTypes: false })) {
    if (!/\.(js|html|py|webmanifest)$/.test(f) || String(f).includes("node_modules")) continue;
    assert.ok(!readFileSync(join(import.meta.dirname, dir, f), "utf8").includes("\u05e1\u05d5\u05db\u05df"), `${dir}/${f}: mentions an agent`);
  }
}
console.log("owner-final.test: passed");
