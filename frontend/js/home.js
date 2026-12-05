// home.html: "שלום <שם>", the big microphone (simulated: it opens the typing box), "היום שלך" from the appointments route.
import { api } from "./api.js";
import { $, el } from "./dom.js";
import { EXAMPLES, mountVoice } from "./agent.js";
import { boot, APPT_KIND, APPT_STATUS, TZ, bdi, dayStart, fmtDT, fmtT, guard, ilDate, q } from "./ui.js";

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
  $("#content").replaceChildren(slot, todayCard);
  mountVoice(slot, { page: "home", big: true, examples: EXAMPLES.home, hide: (h) => { todayCard.hidden = h; } });
}
