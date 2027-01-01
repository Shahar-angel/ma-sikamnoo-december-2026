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

// ---- the hour grid ----
import { hourOf, hours, layout } from "../js/week.js";
const v = (id, starts_at, duration_minutes = 60) => ({ id, starts_at, duration_minutes });
const at = (blocks) => blocks.map((b) => [b.a.id, b.top, b.len, b.col, b.cols]);
assert.equal(hourOf("2027-01-03T06:30:00Z"), 8.5);
assert.equal(hourOf("2027-07-03T06:30:00Z"), 9.5); // summer clock
assert.deepEqual(at(layout([v("a", "2027-01-03T07:00:00Z", 120), v("b", "2027-01-03T08:00:00Z"), v("c", "2027-01-03T09:00:00Z")])), [["a", 9, 2, 0, 2], ["b", 10, 1, 1, 2], ["c", 11, 1, 0, 1]]);
assert.deepEqual(at(layout([v("a", "2027-01-03T07:00:00Z", 240), v("b", "2027-01-03T07:30:00Z", 30), v("c", "2027-01-03T08:30:00Z", 30)])).map((x) => x.slice(3)), [[0, 2], [1, 2], [1, 2]]); // one long visit beside two short ones
assert.deepEqual(at(layout([v("a", "2027-01-03T07:00:00Z", 15), v("b", "2027-01-03T07:20:00Z")])).map((x) => x.slice(3)), [[0, 2], [1, 2]]); // a short one still takes a finger's room
assert.deepEqual(hours([]), [7, 19]);
assert.deepEqual(hours([v("early", "2027-01-03T03:30:00Z"), v("late", "2027-01-03T19:00:00Z", 90)]), [5, 23]);
assert.deepEqual(hours([v("night", "2027-01-03T21:00:00Z", 180)]), [7, 24]); // 23:00 for three hours stops at midnight
assert.deepEqual(at(layout([v("night", "2027-01-03T21:00:00Z", 180)])), [["night", 23, 1, 0, 1]]);
assert.equal(layout([v("midnight", "2027-01-02T22:00:00Z")])[0].top, 0);
assert.equal(layout([v("dst", "2027-03-26T01:00:00Z")])[0].top, 4); // the night the clock moves forward: 01:00 UTC is 04:00 on the wall
console.log("calendar: ok");
