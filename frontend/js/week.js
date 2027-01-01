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
