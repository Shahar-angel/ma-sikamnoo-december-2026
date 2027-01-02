// home.html: "שלום <שם>", the big recording, the figures, "מחכה לכם" and "היום שלך". Home is for starting new work: no news list, nothing is marked read.
import { api } from "./api.js";
import { $, el } from "./dom.js";
import { EXAMPLES, mountVoice } from "./agent.js";
import { notifyState } from "./notify.js";
import { firstIntro } from "./intro.js";
import { customerCard, overview } from "./board.js";
import { reconnectBox } from "./gcal.js";
import { boot, APPT_KIND, APPT_STATUS, TZ, bdi, dayStart, fmtDT, fmtT, guard, ilDate, liveRefresh, q, redraw } from "./ui.js";

if (boot("home")) guard($("#content"), load);

async function load() {
  let p;
  try { p = await api("/profile"); } catch (e) { if (e.status === 404) { location.replace("/pages/profile.html"); return; } throw e; } // no profile yet: first login
  $("#h1").textContent = `שלום ${p.full_name}`;
  $("#band-date").textContent = new Intl.DateTimeFormat("he-IL", { timeZone: TZ, weekday: "long", day: "numeric", month: "long" }).format(new Date());
  document.title = `שלום ${p.full_name} – מה סיכמנו`;
  const t = ilDate(), from = dayStart(t.y, t.m, t.d), tomorrow = dayStart(t.y, t.m, t.d + 1);
  const upcoming = (await api(`/appointments?${q({ from, to: dayStart(t.y, t.m, t.d + 31), limit: 100 })}`)).items; // the next 31 days: today's, and who has not answered yet
  const today = upcoming.filter((a) => Date.parse(a.starts_at) < Date.parse(tomorrow));
  const later = upcoming.find((a) => Date.parse(a.starts_at) >= Date.parse(tomorrow));
  const waiting = upcoming.filter((a) => a.status === "proposed").length;
  const slot = el("div", { id: "voice" });
  const weekday = new Intl.DateTimeFormat("he-IL", { timeZone: TZ, weekday: "long" }).format(new Date()).replace(/^יום /, "");
  const visit = (a) => el("li", {}, el("a", { class: "item", href: `/pages/customer.html?${q({ id: a.customer_id })}` },
    el("span", { class: "name" }, bdi(fmtT(a.starts_at)), " · ", a.customer_name || "לקוח", " · ", APPT_KIND[a.kind] || a.kind),
    el("span", { class: "sub" }, [a.location, APPT_STATUS[a.status] || a.status].filter(Boolean).join(" · "))));
  const todayCard = el("div", { class: "card today-card", role: "group", "aria-labelledby": "today-h" }, el("h2", { id: "today-h" }, "היום שלך"),
    el("p", { class: "tag", id: "today-date" }, `${weekday}, ${t.d}.${t.m}.${t.y}`),
    today.length ? el("ul", { class: "list", "aria-label": "הביקורים של היום" }, ...today.map(visit)) : el("p", { id: "today-empty" }, "אין ביקורים היום"),
    !today.length && later ? el("p", { class: "mut", id: "today-next" }, "הביקור הבא: ", bdi(fmtDT(later.starts_at)), `, ${later.customer_name || "לקוח"}`) : null,
    waiting ? el("p", { class: "mut" }, `לקוחות שעוד לא ענו: ${waiting}`) : null);
  const cal = el("div", { class: "card", role: "group", "aria-labelledby": "gcal-h", hidden: true }); // shown only when the calendar connection broke
  const mine = el("div", { class: "card mine-card", role: "group", "aria-labelledby": "mine-h", hidden: true }); // "מחכה לכם": the board's first group, most urgent first
  const glance = el("div", {}); // who waits, who is waited for, the money: filled with the board
  // what comes first follows the state: a visit in the next three hours, then what waits for him. Decided when the page opens: nothing moves while he reads
  const soon = today.some((a) => a.status !== "cancelled" && Date.parse(a.starts_at) - Date.now() < 3 * 3600000 && Date.parse(a.starts_at) + (a.duration_minutes || 60) * 60000 > Date.now());
  $("#content").replaceChildren(slot, glance, mine, ...(soon ? [todayCard] : []), cal, ...(soon ? [] : [todayCard]));
  let waits = 0;
  let seen = "";
  const drawBoard = (b) => {
    if (JSON.stringify(b) === seen) return;
    seen = JSON.stringify(b);
    const list = b.items.filter((i) => i.group === "mine");
    waits = list.length;
    if (b.items.length && b.money) { glance.replaceChildren(overview(b, { counts: true })); glance.hidden = todayCard.hidden; }
    if (!waits) { mine.replaceChildren(); mine.hidden = true; return; }
    mine.replaceChildren(el("h2", { id: "mine-h" }, `מחכה לכם (${waits})`), el("ul", { class: "list", "aria-label": "מחכה לכם" }, ...list.slice(0, 3).map(customerCard)),
      ...(waits > 3 ? [el("a", { class: "btn secondary block", id: "mine-all", href: "/pages/customers.html" }, "לכל מה שמחכה")] : []));
    mine.hidden = todayCard.hidden;
  };
  api("/customers/board").then((b) => { firstIntro(b.items.length); drawBoard(b); }).catch(() => {}); // the first time, with nothing here yet: the short explanation
  liveRefresh(async () => { // an answer shows up by itself
    const b = await api("/customers/board");
    if (JSON.stringify(b) !== seen && !redraw(() => drawBoard(b))) return false;
  });
  let broken = false;
  api("/calendar/google").then((s) => { if (s.status !== "needs_reconnect") return; broken = true; cal.append(el("h2", { id: "gcal-h" }, "יומן Google"), ...reconnectBox()); cal.hidden = todayCard.hidden; }).catch(() => {}); // the home screen never depends on it
  const away = (h) => { glance.hidden = h; mine.hidden = h || !waits; todayCard.hidden = h; cal.hidden = h || !broken; };
  mountVoice(slot, { page: "home", big: true, examples: EXAMPLES.home, hide: away });
  if (p.notifications === true) notifyWhileOpen();
}

// A device without Web Push notifies only while the app is open (notify.js, mode "page"). Web Push does it by itself otherwise.
// The system notification never carries customer-written text (it would look like it comes from the app).
async function notifyWhileOpen() {
  const st = await notifyState().catch(() => null);
  if (st?.mode !== "page" || !st.on) return;
  let known = null;
  const poll = async () => {
    const items = (await api("/customer-news").catch(() => null))?.items;
    if (!items) return;
    for (const n of known ? items.filter((x) => !known.has(x.id)).slice(0, 3) : []) {
      try { new Notification("מה סיכמנו", { body: `${n.customer_name} ענה/תה. הפרטים באפליקציה.`, lang: "he", dir: "rtl", tag: n.id }); } catch { /* some browsers refuse outside a service worker */ }
    }
    known = new Set(items.map((n) => n.id));
  };
  poll();
  setInterval(poll, 60000);
}
