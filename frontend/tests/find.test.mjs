// The quick search of the customers screen: Hebrew as it is typed and as it is said.
import assert from "node:assert/strict";
import { find } from "../js/find.js";

const people = [
  { full_name: "דנה כהן", phone: "050-123-4567", address: "הרצל 5, רעננה", title: "נזילה במטבח", titles: ["נזילה במטבח", "החלפת דוד"] },
  { full_name: "דנה לוי", phone: "+972 52 765 4321", address: "הגפן 2, חיפה", title: "ברז דולף", titles: ["ברז דולף"] },
  { full_name: "משה אברהם", phone: "03-6001000", address: "ויצמן 10, כפר סבא", title: null, titles: [] },
  { full_name: "אדנה שחם", phone: "054-9999999", address: "", title: "צביעה", titles: ["צביעה"] },
];
const names = (q) => find(people, q).map((p) => p.full_name);

assert.deepEqual(names(""), []);
assert.deepEqual(names("   "), []);
assert.deepEqual(names("ד").slice(0, 2), ["דנה כהן", "דנה לוי"]); // from the first character, word starts first
assert.deepEqual(names("דנה"), ["דנה כהן", "דנה לוי", "אדנה שחם"]); // in the middle of a word too, last
assert.deepEqual(names("תמצא לי את דנה מרעננה"), ["דנה כהן"]);
assert.deepEqual(names("דנה בחיפה"), ["דנה לוי"]);
assert.deepEqual(names("כהנ"), ["דנה כהן"]); // a wrong final letter
assert.deepEqual(names("אברהמ"), ["משה אברהם"]);
assert.deepEqual(names("1234567"), ["דנה כהן"]);
assert.deepEqual(names("050-123"), ["דנה כהן"]);
assert.deepEqual(names("0527654321"), ["דנה לוי"]); // +972 is 0
assert.deepEqual(names("דוד"), ["דנה כהן"]); // an earlier job's title
assert.deepEqual(names("ברז"), ["דנה לוי"]);
assert.deepEqual(names("כפר סבא"), ["משה אברהם"]);
assert.deepEqual(names("משה"), ["משה אברהם"]); // a name that starts like a prefix is not stripped
assert.deepEqual(names("שירה"), []);
assert.deepEqual(names("<b>"), []);
assert.deepEqual(names("דנה מאילת"), []);
console.log("find: ok");
