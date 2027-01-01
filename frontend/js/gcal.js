// The Google Calendar connect button, and the box shown when the connection expired or was revoked (Google's "Testing" mode ends it after
// 7 days). Used by the appointments page and the home screen. What was waiting is written to the calendar after reconnecting.
import { api } from "./api.js";
import { announce, el } from "./dom.js";

export const EXPIRED = "החיבור ליומן Google פג או בוטל. הביקורים נשמרים כאן כרגיל, ואחרי חיבור מחדש הם ייכתבו ביומן.";

export function connectButton(label = "חיבור ליומן Google", id) {
  const b = el("button", { type: "button", class: "btn secondary block", id }, label);
  b.addEventListener("click", async () => {
    b.setAttribute("aria-disabled", "true");
    try {
      const { auth_url } = await api("/calendar/google/start", { method: "POST" });
      if (!/^https:\/\/accounts\.google\.com\//.test(auth_url)) throw new Error("כתובת החיבור אינה תקינה");
      location.assign(auth_url);
    } catch (e) { b.removeAttribute("aria-disabled"); if (e.status !== 401) announce(e.message, { error: true }); }
  });
  return b;
}

export const reconnectBox = () => [el("p", { class: "warn", id: "gcal-expired" }, EXPIRED), connectButton("חיבור מחדש ליומן", "gcal-reconnect")];
