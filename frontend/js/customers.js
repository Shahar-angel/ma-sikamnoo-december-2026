// customers.html: search (name, phone or address; up to 10, active first) or the latest customers, 10 at a time.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, setError, showErrors, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { micFor } from "./openform.js";
import { boot, WO_STATUS, bdi, guard, q } from "./ui.js";

if (boot("customers")) init();

function init() {
  const content = $("#content");
  const input = el("input", { id: "q", name: "q", type: "search", maxlength: 60, autocomplete: "off", "aria-describedby": "q-hint q-err" });
  const form = el("form", { class: "form", role: "search", novalidate: true, method: "post" },
    el("div", { class: "field" }, el("label", { for: "q" }, "חיפוש לקוח"), el("span", { class: "hint", id: "q-hint" }, "שם, טלפון או כתובת"), input, micFor(input, "חיפוש לקוח", "text"), el("span", { class: "error", id: "q-err" })),
    el("button", { type: "submit", class: "btn primary block" }, "חיפוש"));
  const results = el("div", { id: "results", tabindex: "-1" });
  content.replaceChildren(form, results);
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    clearAnnounce();
    const v = input.value.trim();
    if (v.length < 2) { showErrors([input], [{ input, message: "יש להזין לפחות 2 תווים: שם, טלפון או כתובת" }]); return; }
    setError(input, "");
    guard(results, () => show(results, `/customers?${q({ q: v })}`, false, v));
  });
  voiceOn("customers");
  const term = new URLSearchParams(location.search).get("q"); // "חפש את משה" (voice) lands here with the search filled
  if (term && term.trim().length >= 2) { input.value = term.trim().slice(0, 60); form.requestSubmit(); }
  else guard(results, () => show(results, `/customers?${q({ limit: 10 })}`, true));
}

const OPEN = new Set(["open", "awaiting_customer_approval", "awaiting_action", "in_progress"]);
function item(c) {
  const w = c.active_work_order;
  return el("li", {}, el("a", { class: "item", href: `/pages/customer.html?${q({ id: c.id })}` },
    el("span", { class: "name" }, c.full_name), el("span", { class: "sub" }, bdi(c.phone), " · ", c.address),
    w ? el("span", { class: "sub" }, `עבודה פעילה: ${w.title} (${WO_STATUS[w.status] || w.status})`) : null,
    w && OPEN.has(w.status) && !w.next_visit_at ? el("span", { class: "sub warn-text" }, "אין מועד") : null)); // an open job and no future visit
}

async function show(box, path, paged, term) {
  let offset = 0;
  const list = el("ul", { class: "list", "aria-label": term ? `תוצאות החיפוש ${term}` : "הלקוחות האחרונים" });
  const more = el("button", { type: "button", class: "btn secondary block" }, "הצגת עוד");
  async function page() {
    const out = await api(paged ? `${path}&offset=${offset}` : path);
    list.append(...out.items.map(item));
    offset += out.items.length;
    more.hidden = !paged || out.items.length < 10;
    return out.items.length;
  }
  const n = await page();
  if (!n && !offset) { box.replaceChildren(stateBox("empty", term ? "לא נמצאו לקוחות. אפשר לנסות שם, טלפון או כתובת אחרים." : "אין עדיין לקוחות. לקוח נוסף כשפותחים עבודה.")); announce(term ? "לא נמצאו לקוחות" : "אין עדיין לקוחות"); return; }
  box.replaceChildren(el("h2", {}, term ? `נמצאו ${n}` : "הלקוחות האחרונים"), list, more);
  if (term) announce(`נמצאו ${n} לקוחות`);
  more.addEventListener("click", async () => {
    const before = list.children.length;
    try { await page(); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); return; }
    list.children[before]?.querySelector("a").focus();
  });
}
