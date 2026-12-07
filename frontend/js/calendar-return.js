// calendar-return.html: where Google sends the browser back. The one-time code and state are removed from the address at once
// (history.replaceState), then posted with the user's own token. They are never logged or kept.
import { api } from "./api.js";
import { $, el, stateBox } from "./dom.js";
import { boot } from "./ui.js";

const p = new URLSearchParams(location.search);
const code = p.get("code"), state = p.get("state"), denied = p.get("error");
history.replaceState(null, "", location.pathname);
const content = $("#content");
const back = el("a", { class: "btn primary block", href: "/pages/appointments.html" }, "להפגישות שלי");

if (boot("calendar-return")) {
  if (denied || !code || !state) content.replaceChildren(stateBox("error", denied ? "החיבור ליומן בוטל. אפשר לנסות שוב." : "הקישור חסר פרטים. אפשר לנסות לחבר שוב."), back);
  else {
    content.replaceChildren(stateBox("loading", "מחברים את היומן…"));
    api("/calendar/google/callback", { method: "POST", body: { code, state } })
      .then(() => content.replaceChildren(el("div", { class: "card" }, el("span", { class: "tag" }, "✓ היומן חובר")), back))
      .catch((e) => { if (e.status !== 401) content.replaceChildren(stateBox("error", e.message), back); });
  }
}
