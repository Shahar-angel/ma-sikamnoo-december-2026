// home.html: "שלום <שם>", the big microphone (simulated: it opens the typing box), "היום שלך" from the appointments route.
import { api } from "./api.js";
import { $, el } from "./dom.js";
import { homeFlow, micIcon, NOTE, talk } from "./agent.js";
import { boot, dayStart, fmtT, guard, ilDate, q } from "./ui.js";

if (boot("home")) guard($("#content"), load);

async function load() {
  let p;
  try { p = await api("/profile"); } catch (e) { if (e.status === 404) { location.replace("/pages/profile.html"); return; } throw e; } // no profile yet: first login
  $("#h1").textContent = `שלום ${p.full_name}`;
  document.title = `שלום ${p.full_name} – מה סיכמנו`;
  const t = ilDate(), from = dayStart(t.y, t.m, t.d), tomorrow = dayStart(t.y, t.m, t.d + 1);
  const upcoming = (await api(`/appointments?${q({ from, to: dayStart(t.y, t.m, t.d + 31) })}`)).items; // the next 31 days: today's, and who has not answered yet
  const today = upcoming.filter((a) => Date.parse(a.starts_at) < Date.parse(tomorrow));
  const next = today.find((a) => Date.parse(a.starts_at) > Date.now());
  const waiting = upcoming.filter((a) => a.status === "proposed").length;
  const mic = el("button", { type: "button", class: "mic", id: "mic", "aria-label": "לדבר עם הסוכן" }, micIcon());
  const typing = el("button", { type: "button", class: "link", id: "typing" }, "להקליד במקום");
  const open = (via) => () => {
    const back = () => el("button", { type: "button", class: "link", id: "back" }, "חזרה");
    talk($("#content"), { ...homeFlow(), back: () => { const b = back(); b.addEventListener("click", () => { guard($("#content"), load).then(() => $("#mic").focus()); }); return b; } }, { note: via === "mic" ? NOTE : "" });
  };
  mic.addEventListener("click", open("mic")); typing.addEventListener("click", open("typing"));
  $("#content").replaceChildren(mic, el("p", { class: "mic-label" }, "לחצו ודברו"), el("div", { class: "row" }, typing),
    el("div", { class: "card", role: "group", "aria-labelledby": "today-h" }, el("h2", { id: "today-h" }, "היום שלך"),
      el("div", { class: "today" }, el("span", {}, `פגישות היום: ${today.length}`, next ? el("span", {}, " · הבאה ב-", el("bdi", {}, fmtT(next.starts_at))) : ""),
        el("span", {}, `לקוחות שעוד לא ענו: ${waiting}`))));
}
