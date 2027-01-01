// The week's days and words: Israel calendar days, across the clock change, and "how long until".
import assert from "node:assert/strict";
import { dayKey, until, weekDays, weekRange } from "../js/week.js";

const days = weekDays(0, new Date("2027-03-25T22:30:00Z")); // already the 26th in Israel; the clock moves forward that night
assert.deepEqual(days.map((d) => dayKey(weekRange([d, d, d, d, d, d, d]).from)), ["2027-03-26", "2027-03-27", "2027-03-28", "2027-03-29", "2027-03-30", "2027-03-31", "2027-04-01"]);
assert.equal(days[0].letter, "ו'");
assert.equal(days[0].today, true);
assert.equal(days.filter((d) => d.today).length, 1);
const r = weekRange(days);
assert.equal(dayKey(r.from), "2027-03-26");
assert.equal(dayKey(r.to), "2027-04-02");
assert.equal(Date.parse(r.to) - Date.parse(r.from), 7 * 864e5 - 36e5); // one hour shorter: the clock change
assert.equal(weekDays(1, new Date("2026-12-30T10:00:00Z"))[0].d, 6); // over the new year
assert.equal(weekDays(-1, new Date("2027-01-02T10:00:00Z"))[0].today, false);

const now = new Date("2027-01-03T08:00:00Z");
assert.equal(until("2027-01-03T08:20:00Z", now), "בעוד 20 דקות");
assert.equal(until("2027-01-03T10:00:00Z", now), "בעוד שעתיים");
assert.equal(until("2027-01-03T07:00:00Z", now), "עכשיו");
assert.equal(until("2027-01-04T07:00:00Z", now), "מחר");
assert.equal(until("2027-01-08T07:00:00Z", now), "בעוד 5 ימים");
console.log("week: ok");
