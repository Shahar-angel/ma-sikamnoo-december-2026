// home.html: a placeholder until round 2. Greets by name; no profile yet means first login, so go to the profile form.
import { goLogin, requireSession, signOut } from "./auth.js";
import { api } from "./api.js";
import { $, el, focusHeading, stateBox } from "./dom.js";

if (requireSession("home")) {
  $("#signout").addEventListener("click", async () => { await signOut(); goLogin(); });
  load();
}

async function load() {
  const box = $("#content"), hadFocus = box.contains(document.activeElement); // a retry button was just pressed
  box.replaceChildren(stateBox("loading", "טוענים…"));
  try {
    const p = await api("/profile");
    $("#h1").textContent = `שלום ${p.full_name}`;
    document.title = `שלום ${p.full_name} – מה סיכמנו`;
    box.replaceChildren(el("p", { class: "mut" }, "המסך הראשי בהכנה. בינתיים אפשר לעדכן את הפרטים שלכם."),
      el("a", { class: "btn secondary", href: "/pages/profile.html" }, "לפרופיל שלי"));
  } catch (e) {
    if (e.status === 404) { location.replace("/pages/profile.html"); return; }
    if (e.status === 401) return; // already redirected to the login page
    box.replaceChildren(stateBox(e.retry ? "offline" : "error", e.message, load));
  }
  if (hadFocus) focusHeading();
}
