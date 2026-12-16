// home.html: "שלום <שם>", the big microphone (simulated: it opens the typing box), "היום שלך" from the appointments route.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading } from "./dom.js";
import { EXAMPLES, mountVoice } from "./agent.js";
import { boot, APPT_KIND, APPT_STATUS, TZ, bdi, dayStart, fmtDT, fmtT, guard, ilDate, q, stateTag } from "./ui.js";

if (boot("home")) guard($("#content"), load);

async function load() {
  let p;
  try { p = await api("/profile"); } catch (e) { if (e.status === 404) { location.replace("/pages/profile.html"); return; } throw e; } // no profile yet: first login
  $("#h1").textContent = `שלום ${p.full_name}`;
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
  const news = newsBox();
  $("#content").replaceChildren(slot, news.node, todayCard); // the mic first, then what is new (only when there is something), then the quiet "today" box
  mountVoice(slot, { page: "home", big: true, examples: EXAMPLES.home, hide: (h) => { todayCard.hidden = h; news.setAway(h); } });
  news.start();
}

// "חדש מהלקוחות": what the customers decided since the professional last marked it seen (the mark lives on the profile, so it is right on every device).
// While the page is open and visible it is checked about once a minute; a new decision is announced, and shown as a browser notification only if the professional allowed it from the button.
// shortcut: no push while the app is closed (a later phase); upgrade with a service worker and web push.
function newsBox() {
  const list = el("ul", { class: "list", "aria-label": "החלטות חדשות של לקוחות" });
  const seenBtn = el("button", { type: "button", class: "btn secondary", id: "news-seen" }, "סימון הכול כנקרא");
  const notifyBtn = el("button", { type: "button", class: "btn secondary", id: "notify-on" }, "הפעלת התראות");
  const notifyNote = el("p", { class: "mut", id: "notify-note" });
  const node = el("div", { class: "card news", role: "group", "aria-labelledby": "news-h", hidden: true }, el("h2", { id: "news-h" }, "חדש מהלקוחות"), list, el("div", { class: "news-actions" }, seenBtn));
  const notifyRow = el("div", { class: "news-actions" }, notifyBtn, notifyNote);
  node.append(notifyRow);
  let items = [], known = null, busy = false, away = false;
  const canNotify = "Notification" in window;
  const MSG = { granted: "התראות הופעלו. יופיעו כשהאפליקציה פתוחה.", denied: "הדפדפן חסם התראות. אפשר להפעיל אותן בהגדרות האתר (המנעול ליד הכתובת).", none: "הדפדפן הזה לא תומך בהתראות." };
  // the note under the button always says the state in words; the button is there only while the browser has not been asked yet
  const syncNotify = () => {
    const p = canNotify ? Notification.permission : "none";
    notifyBtn.hidden = p !== "default";
    notifyNote.textContent = MSG[p] || "";
    notifyRow.hidden = !canNotify; // a browser without notifications has nothing to press: no button, no clutter
  };
  const sync = () => { node.hidden = away || !items.length; }; // the card (with the notifications button inside it) shows only while there is news
  const render = () => {
    list.replaceChildren(...items.map((n) => el("li", {}, el("a", { class: "item", href: `/pages/customer.html?${q({ id: n.customer_id })}` },
      el("span", { class: "name" }, n.customer_name), el("span", {}, n.text), el("span", { class: "sub" }, bdi(fmtDT(n.created_at)), " ", n.kind === "feedback" ? stateTag("ok", "משוב") : n.needs_action ? stateTag("act", "דרושה תגובה שלך") : stateTag("ok", "הלקוח ענה"))))));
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
        announce(added.map((n) => `${n.customer_name}: ${n.text}`).join(". "));
        // the system notification never carries customer-written text (it would look like it comes from the app); the page shows it
        if (canNotify && Notification.permission === "granted") for (const n of added.slice(0, 3)) { try { new Notification("מה סיכמנו", { body: `${n.customer_name} ענה/תה. הפרטים באפליקציה.`, lang: "he", dir: "rtl", tag: n.id }); } catch { /* some browsers refuse outside a service worker */ } }
      }
    } catch { /* a missed poll is fine: the next one tries again */ } finally { busy = false; }
  }
  seenBtn.addEventListener("click", async () => {
    if (!items.length) return;
    clearAnnounce(); seenBtn.setAttribute("aria-disabled", "true");
    try { await api("/customer-news/seen", { method: "POST", body: { up_to: items[0].created_at } }); items = []; render(); announce("✓ סומן כנקרא"); focusHeading(); }
    catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { seenBtn.removeAttribute("aria-disabled"); }
  });
  notifyBtn.addEventListener("click", async () => { // the only place permission is asked: an explicit press
    if (!canNotify) { notifyNote.textContent = MSG.none; announce(MSG.none, { error: true }); return; }
    notifyBtn.setAttribute("aria-disabled", "true");
    // old Safari takes a callback and returns nothing; the others return a promise: both end in the same state
    await new Promise((done) => { try { const r = Notification.requestPermission(done); if (r && r.then) r.then(done, done); } catch { done(); } });
    notifyBtn.removeAttribute("aria-disabled");
    syncNotify(); sync();
    const granted = Notification.permission === "granted";
    announce(granted ? MSG.granted : Notification.permission === "denied" ? MSG.denied : "לא נבחר. אפשר ללחוץ שוב על \"הפעלת התראות\".", { error: !granted });
    if (!granted && Notification.permission === "default") notifyNote.textContent = "לא נבחר. אפשר ללחוץ שוב על \"הפעלת התראות\".";
  });
  syncNotify(); sync();
  return { node, get count() { return items.length; }, setAway(h) { away = h; sync(); }, start() {
    poll(true);
    setInterval(() => { if (document.visibilityState === "visible") poll(false); }, 60000);
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") poll(false); });
  } };
}
