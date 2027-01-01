// The week's days and words, without the DOM (tests/week.test.mjs). Days are Israel calendar days: the clock change never moves a visit to another day.
import { dayStart, ilDate } from "./ui.js";

export const LETTERS = ["א'", "ב'", "ג'", "ד'", "ה'", "ו'", "ש'"]; // Sunday first
const key = ({ y, m, d }) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
export const dayKey = (iso) => key(ilDate(new Date(iso)));

// seven days starting today, moved by whole weeks: [{ key, y, m, d, letter, today }]
export function weekDays(offset = 0, now = new Date()) {
  const t = ilDate(now), today = key(t);
  return Array.from({ length: 7 }, (_, n) => {
    const c = new Date(Date.UTC(t.y, t.m - 1, t.d + offset * 7 + n)); // calendar arithmetic only: no time zone in it
    const day = { y: c.getUTCFullYear(), m: c.getUTCMonth() + 1, d: c.getUTCDate() };
    return { ...day, key: key(day), letter: LETTERS[c.getUTCDay()], today: key(day) === today };
  });
}
export const weekRange = (days) => ({ from: dayStart(days[0].y, days[0].m, days[0].d), to: dayStart(days[6].y, days[6].m, days[6].d + 1) });

// "בעוד 20 דקות" / "בעוד שעתיים" / "מחר" / "בעוד 3 ימים"
export function until(iso, now = new Date()) {
  const min = Math.round((Date.parse(iso) - now.getTime()) / 60000);
  if (min <= 0) return "עכשיו";
  if (min < 60) return min === 1 ? "בעוד דקה" : `בעוד ${min} דקות`;
  const days = Math.round((Date.parse(dayKey(iso)) - Date.parse(dayKey(now))) / 864e5);
  if (days === 0) { const h = Math.round(min / 60); return h === 1 ? "בעוד שעה" : h === 2 ? "בעוד שעתיים" : `בעוד ${h} שעות`; }
  return days === 1 ? "מחר" : days === 2 ? "מחרתיים" : `בעוד ${days} ימים`;
}

// ---- the hour grid ----
const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Jerusalem", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
// the hour of the day in Israel, as the clock on the wall shows it: 08:30 -> 8.5
export function hourOf(iso) { const [h, m] = clock.format(new Date(iso)).split(":").map(Number); return h + m / 60; }
const LEAST = 0.75; // hours: a block is never drawn shorter than a finger (44px), so a short visit also takes this room
const drawn = (a) => { const top = Math.min(hourOf(a.starts_at), 24 - LEAST); return { a, top, end: Math.min(24, top + Math.max(LEAST, (a.duration_minutes || 60) / 60)) }; };

// one day's visits placed on the grid: top and len in hours from midnight; visits that overlap share the width (col of cols). A visit past midnight stops there.
export function layout(visits) {
  const out = [];
  let group = [], cols = [], until = -1;
  const close = () => { for (const b of group) b.cols = cols.length; group = []; cols = []; };
  for (const b of visits.map(drawn).sort((x, y) => x.top - y.top || y.end - x.end)) {
    if (b.top >= until) close();
    const free = cols.findIndex((end) => end <= b.top);
    b.col = free < 0 ? cols.length : free;
    cols[b.col] = b.end;
    until = Math.max(until, b.end);
    b.len = b.end - b.top;
    group.push(b); out.push(b);
  }
  close();
  return out;
}

// the hours the week's grid shows: 07:00 to 19:00, wider when a visit is earlier or later
export function hours(visits) {
  const all = visits.map(drawn);
  return [Math.floor(Math.min(7, ...all.map((b) => b.top))), Math.ceil(Math.max(19, ...all.map((b) => b.end)))];
}
