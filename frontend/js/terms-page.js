// terms.html: one explicit action records the acceptance, then on to the page the person came from (a short list of pages only: no open redirect).
import { goLogin, hasSession, nextUrl, signOut } from "./auth.js";
import { acceptTerms } from "./terms.js";
import { $, announce, clearAnnounce } from "./dom.js";

if (!hasSession()) goLogin("home");
else {
  let busy = false;
  $("#accept").addEventListener("click", async () => {
    if (busy) return;
    busy = true; clearAnnounce(); $("#accept").setAttribute("aria-disabled", "true");
    try { await acceptTerms(); location.replace(nextUrl() || "/pages/home.html"); }
    catch (e) { if (e.status !== 401) announce(e.message || "משהו השתבש. נסו שוב.", { error: true }); busy = false; $("#accept").removeAttribute("aria-disabled"); }
  });
  $("#decline").addEventListener("click", async () => { await signOut(); goLogin(); });
}
