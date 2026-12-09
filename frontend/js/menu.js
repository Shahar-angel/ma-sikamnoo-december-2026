// The page menu: a button at the top right that opens the list of the app's pages. Keyboard and screen reader: aria-expanded on the button,
// focus moves to the first page when it opens, Escape closes it and returns focus to the button, Tab out of it or a click elsewhere closes it.
import { $ } from "./dom.js";

export function initMenu() {
  const btn = $("#menu-btn"), menu = $("#menu");
  if (!btn || !menu) return;
  const set = (open) => { menu.hidden = !open; btn.setAttribute("aria-expanded", String(open)); };
  for (const a of menu.querySelectorAll("a")) if (new URL(a.href).pathname === location.pathname) a.setAttribute("aria-current", "page");
  btn.addEventListener("click", () => { const open = menu.hidden; set(open); if (open) menu.querySelector("a,button")?.focus(); });
  document.addEventListener("keydown", (ev) => { if (ev["key"] === "Escape" && !menu.hidden && !document.querySelector("dialog[open]")) { set(false); btn.focus(); } });
  document.addEventListener("click", (ev) => { if (!menu.hidden && !menu.contains(ev.target) && !btn.contains(ev.target)) set(false); });
  menu.addEventListener("focusout", (ev) => { if (ev.relatedTarget && !menu.contains(ev.relatedTarget) && ev.relatedTarget !== btn) set(false); });
}
