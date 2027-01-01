// home.html: "שלום <שם>", the big microphone (simulated: it opens the typing box), "היום שלך" from the appointments route.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading } from "./dom.js";
import { EXAMPLES, mountVoice } from "./agent.js";
import { agentOn, framed, homeItems, talkToAgent } from "./agentbar.js";
import { notifyState } from "./notify.js";
import { firstIntro } from "./intro.js";
import { customerCard, overview } from "./board.js";
import { reconnectBox } from "./gcal.js";
import { boot, APPT_KIND, APPT_STATUS, TZ, bdi, dayStart, fmtDT, fmtT, guard, ilDate, liveRefresh, q, stateTag } from "./ui.js";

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
  const news = newsBox(p.notifications === true);
  const cal = el("div", { class: "card", role: "group", "aria-labelledby": "gcal-h", hidden: true }); // shown only when the calendar connection broke
  const open = el("div", { id: "open-items" }); // "עוד לא סיימנו": the agent's open subjects, only when there are any
  const mine = el("div", { class: "card mine-card", role: "group", "aria-labelledby": "mine-h", hidden: true }); // "מחכה לכם": the board's first group, most urgent first
  const glance = el("div", {}); // who waits, who is waited for, the money: filled with the board
  // what comes first follows the state: a visit in the next three hours, then answers that arrived, then what waits for him. Decided when the page opens: nothing moves while he reads
  const soon = today.some((a) => a.status !== "cancelled" && Date.parse(a.starts_at) - Date.now() < 3 * 3600000 && Date.parse(a.starts_at) + (a.duration_minutes || 60) * 60000 > Date.now());
  $("#content").replaceChildren(slot, glance, mine, ...(soon ? [todayCard] : []), cal, news.node, open, ...(soon ? [] : [todayCard]));
  let waits = 0;
  let seen = "";
  const drawBoard = (b) => {
    if (JSON.stringify(b) === seen) return;
    seen = JSON.stringify(b);
    const list = b.items.filter((i) => i.group === "mine");
    waits = list.length;
    // what has its card here is not said again by the news or by the guide's line
    const here = list.slice(0, 3).flatMap((i) => [i.id, i.ids.work_order_id]).filter(Boolean);
    news.skip(new Set(here));
    const line = slot.parentElement?.querySelector("[data-agent-guide]");
    if (line) { line.dataset.shown = here.join(" "); if (here.some((id) => line.querySelector("a")?.href.includes(id))) line.replaceChildren(); }
    if (b.items.length && b.money) { glance.replaceChildren(overview(b, { counts: true })); glance.hidden = todayCard.hidden; }
    if (!waits) { mine.replaceChildren(); mine.hidden = true; return; }
    mine.replaceChildren(el("h2", { id: "mine-h" }, `מחכה לכם (${waits})`), el("ul", { class: "list", "aria-label": "מחכה לכם" }, ...list.slice(0, 3).map(customerCard)),
      ...(waits > 3 ? [el("a", { class: "btn secondary block", id: "mine-all", href: "/pages/customers.html?tab=mine" }, "לכל מה שמחכה")] : []));
    mine.hidden = todayCard.hidden;
  };
  api("/customers/board").then((b) => { if (!framed) firstIntro(b.items.length); drawBoard(b); }).catch(() => {}); // the first time, with nothing here yet: the short explanation
  liveRefresh(async () => drawBoard(await api("/customers/board"))); // an answer shows up when he comes back to the screen
  let broken = false;
  api("/calendar/google").then((s) => { if (s.status !== "needs_reconnect") return; broken = true; cal.append(el("h2", { id: "gcal-h" }, "יומן Google"), ...reconnectBox()); cal.hidden = todayCard.hidden; }).catch(() => {}); // the home screen never depends on it
  const away = (h) => { glance.hidden = h; mine.hidden = h || !waits; todayCard.hidden = h; open.hidden = h; news.setAway(h); cal.hidden = h || !broken; };
  // in the agent's frame the home button presses the host's
  const agent = framed && window.MS_CONFIG.live ? () => window.top.document.querySelector("#agent-start")?.click() : agentOn() ? talkToAgent : null;
  mountVoice(slot, { page: "home", big: true, examples: EXAMPLES.home, hide: away, agent });
  homeItems(open);
  news.start();
}

// "חדש מהלקוחות": what the customers decided and did not leave home yet. An item leaves when the professional opens it (it is marked seen on the server) or marks all as read.
// An item that needs him (the customer asked for another time, or rejected) stays until it is handled; the server derives that from the data and then sends handled: true, shown as "טופל".
// While the page is open and visible it is checked about once a minute; a new decision is announced. Phone notifications follow the one choice in settings (notify.js).
function newsBox(wanted) {
  const list = el("ul", { class: "list", "aria-label": "החלטות חדשות של לקוחות" });
  const seenBtn = el("button", { type: "button", class: "btn secondary", id: "news-seen" }, "סימון הכול כנקרא");
  let inPage = false; // the app itself shows a notification while open: only when the account said "yes", this device allows it and Web Push is not doing it
  if (wanted) notifyState().then((st) => { inPage = st.mode === "page" && st.on; }).catch(() => {});
  const node = el("div", { class: "card news", role: "group", "aria-labelledby": "news-h", hidden: true }, el("h2", { id: "news-h" }, "חדש מהלקוחות"), list, el("div", { class: "news-actions" }, seenBtn));
  let items = [], known = null, busy = false, away = false, skip = new Set();
  // a customer's own words are never covered by the job's card
  const shown = () => items.filter((n) => n.kind === "feedback" || n.message || !skip.has(n.work_order_id));
  const sync = () => { node.hidden = away || !shown().length; }; // the card shows only while there is news
  const quiet = el("p", { class: "sr-only", role: "status" });
  document.body.append(quiet);
  const tag = (n) => n.kind === "feedback" ? stateTag("ok", "משוב") : n.handled ? stateTag("ok", "טופל") : n.needs_action ? stateTag("act", "דרושה תגובה שלך") : stateTag("ok", "הלקוח ענה");
  const render = () => {
    list.replaceChildren(...shown().map((n) => el("li", {}, el("a", { class: "item", href: `/pages/customer.html?${q({ id: n.customer_id })}`, "data-news": n.id },
      el("span", { class: "name" }, n.customer_name), el("span", {}, n.text), el("span", { class: "sub" }, bdi(fmtDT(n.created_at)), " ", tag(n))))));
    sync();
  };
  async function poll(initial) {
    if (busy) return;
    busy = true;
    try {
      const fresh = (await api("/customer-news")).items;
      const ids = new Set(fresh.map((n) => n.id));
      const added = known ? fresh.filter((n) => !known.has(n.id)) : [];
      known = ids; items = fresh; render();
      if (!initial && added.length) {
        // a "no" gets its card under "מחכה לכם": it is read out, not written a second time on the screen
        const said = (list) => list.map((n) => `${n.customer_name}: ${n.text}`).join(". ");
        const seen = added.filter((n) => !n.needs_action);
        if (seen.length) announce(said(seen));
        quiet.textContent = said(added.filter((n) => n.needs_action));
        // the system notification never carries customer-written text (it would look like it comes from the app); the page shows it. Not when Web Push does it already.
        if (inPage && Notification.permission === "granted") for (const n of added.slice(0, 3)) { try { new Notification("מה סיכמנו", { body: `${n.customer_name} ענה/תה. הפרטים באפליקציה.`, lang: "he", dir: "rtl", tag: n.id }); } catch { /* some browsers refuse outside a service worker */ } }
      }
    } catch { /* a missed poll is fine: the next one tries again */ } finally { busy = false; }
  }
  // opening an item marks it seen first (a short wait, never a block), then goes to the card
  list.addEventListener("click", async (ev) => {
    const a = ev.target.closest("a[data-news]");
    if (!a || ev.defaultPrevented || ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    ev.preventDefault();
    try { await Promise.race([api(`/customer-news/${a.dataset.news}/seen`, { method: "POST" }), new Promise((r) => setTimeout(r, 2500))]); } catch { /* going to the card matters more than the mark */ }
    location.assign(a.href);
  });
  seenBtn.addEventListener("click", async () => {
    if (!items.length) return;
    clearAnnounce(); seenBtn.setAttribute("aria-disabled", "true");
    try { // only what was shown is read: with an item kept off this card, each shown one is marked by itself
      const list = shown();
      if (list.length === items.length) await api("/customer-news/seen", { method: "POST", body: { up_to: items[0].created_at } });
      else for (const n of list) await api(`/customer-news/${n.id}/seen`, { method: "POST" });
      known = null; await poll(true); announce(shown().length ? "✓ סומן כנקרא. מה שעוד מחכה לתגובה שלכם נשאר." : "✓ סומן כנקרא"); focusHeading(); }
    catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { seenBtn.removeAttribute("aria-disabled"); }
  });
  sync();
  return { node, skip(ids) { skip = ids; render(); }, setAway(h) { away = h; sync(); }, start() {
    poll(true);
    setInterval(() => { if (document.visibilityState === "visible") poll(false); }, 60000);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") poll(false); });
  } };
}
