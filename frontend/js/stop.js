// stop.html#<token>: stop the messages this link came with. Nothing happens until the button is pressed (link previewers open links).
import { MSG, readJson, send } from "./api.js";
import { $, announce, focusHeading } from "./dom.js";

const BAD = "הקישור אינו תקין. ודאו שפתחתם את הקישור המלא מההודעה.";
const token = location.hash.slice(1);
history.replaceState(null, "", location.pathname); // the token stays in this variable only
const content = $("#content"), button = $("#stop");

if (!/^[A-Za-z0-9_-]{22}$/.test(token)) announce(BAD, { error: true });
else content.hidden = false;

button.addEventListener("click", async () => {
  if (button.getAttribute("aria-disabled") === "true") return;
  button.setAttribute("aria-disabled", "true");
  try {
    const res = await send(window.MS_CONFIG.apiBase + "/unsubscribe", { method: "POST", body: { token } });
    const data = await readJson(res);
    if (res.status === 404 || res.status === 422) { content.hidden = true; announce(BAD, { error: true }); }
    else if (!res.ok) throw new Error(data?.error?.message || MSG.generic);
    else { content.hidden = true; announce(data?.result === "already" ? "✓ ההודעות כבר הופסקו." : "✓ ההודעות הופסקו. לא תקבלו עוד הודעות בדרך הזו."); }
    focusHeading();
  } catch (e) { button.removeAttribute("aria-disabled"); announce(e.message, { error: true }); }
});
