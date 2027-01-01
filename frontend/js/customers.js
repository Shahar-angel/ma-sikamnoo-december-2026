// customers.html: the board. Tabs by where each customer stands (with counts), most urgent first; a small search over everybody.
// The groups, the status line and the next step are the server's (services/nextstep.py); board.js draws the card.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, setError, showErrors, stateBox } from "./dom.js";
import { voiceOn } from "./agent.js";
import { customerCard, overview } from "./board.js";
import { micFor } from "./openform.js";
import { boot, guard, liveRefresh, q } from "./ui.js";

const EMPTY = { mine: "אין משהו שמחכה לכם.", customer: "אף לקוח לא צריך לענות כרגע.", work: "אין עבודות בביצוע או ביקורים קרובים.", done: "עוד אין עבודות שהסתיימו." };
const PAGE = 10;

if (boot("customers")) init();

function init() {
  const content = $("#content");
  const input = el("input", { id: "q", name: "q", type: "search", maxlength: 60, autocomplete: "off", placeholder: "שם, טלפון או כתובת", "aria-describedby": "q-err" });
  const form = el("form", { class: "bsearch", role: "search", novalidate: true, method: "post" },
    el("div", { class: "field" }, el("label", { for: "q", class: "sr-only" }, "חיפוש לקוח לפי שם, טלפון או כתובת"), input, micFor(input, "חיפוש לקוח", "text"), el("span", { class: "error", id: "q-err" })),
    el("button", { type: "submit", class: "btn secondary" }, "חיפוש"));
  const tabs = el("div", { class: "btabs", role: "group", "aria-label": "סינון לפי מצב" });
  const results = el("div", { id: "results", tabindex: "-1" });
  const glance = el("div", {});
  content.replaceChildren(glance, form, tabs, results);

  let board = null;
  const load = async () => (board = await api("/customers/board"));
  const list = (items, label) => {
    const ul = el("ul", { class: "list", "aria-label": label });
    const more = el("button", { type: "button", class: "btn secondary block" }, "הצגת עוד");
    let n = 0;
    const page = () => { ul.append(...items.slice(n, n + PAGE).map(customerCard)); n += PAGE; more.hidden = n >= items.length; };
    more.addEventListener("click", () => { const before = ul.children.length; page(); ul.children[before]?.querySelector("a").focus(); });
    page();
    return [ul, more];
  };

  function show(key) {
    const count = (k) => board.items.filter((i) => i.group === k).length;
    tabs.replaceChildren(...board.groups.map((g) => {
      const b = el("button", { type: "button", class: "btab", "data-tab": g.key, "aria-pressed": String(g.key === key) }, el("span", { class: "n" }, String(count(g.key))), " ", el("span", {}, g.label));
      b.addEventListener("click", () => { input.value = ""; setError(input, ""); history.replaceState(history.state, "", `?${q({ tab: g.key })}`); show(g.key); tabs.querySelector(`[data-tab=${g.key}]`).focus(); });
      return b;
    }));
    const group = board.groups.find((g) => g.key === key), items = board.items.filter((i) => i.group === key);
    results.replaceChildren(el("h2", { class: "sr-only" }, `${group.label}: ${items.length}`),
      ...(items.length ? list(items, group.label) : [stateBox("empty", EMPTY[key]), el("a", { class: "btn primary block", href: "/pages/open.html" }, "פתיחת עבודה חדשה")]));
  }

  function start() {
    if (!board.items.length) {
      tabs.replaceChildren();
      results.replaceChildren(stateBox("empty", "אין עדיין לקוחות. לקוח נוסף כשפותחים עבודה."), el("a", { class: "btn primary block", href: "/pages/open.html" }, "פתיחת עבודה ראשונה"));
      return;
    }
    if (board.money) glance.replaceChildren(overview(board));
    const asked = tabs.querySelector("[aria-pressed=true]")?.dataset.tab || new URLSearchParams(location.search).get("tab");
    show(board.groups.find((g) => g.key === asked)?.key || board.groups.find((g) => board.items.some((i) => i.group === g.key)).key);
  }

  // the server finds (name, phone or address; active first); the cards are the board's
  async function search(term) {
    const [out] = await Promise.all([api(`/customers?${q({ q: term })}`), board || load()]);
    for (const b of tabs.querySelectorAll("button")) b.setAttribute("aria-pressed", "false");
    if (!tabs.children.length) { show("mine"); for (const b of tabs.querySelectorAll("button")) b.setAttribute("aria-pressed", "false"); }
    const found = out.items.map((h) => board.items.find((i) => i.id === h.id)).filter(Boolean);
    if (!found.length) { results.replaceChildren(stateBox("empty", "לא נמצאו לקוחות. אפשר לנסות שם, טלפון או כתובת אחרים.")); announce("לא נמצאו לקוחות"); return; }
    results.replaceChildren(el("h2", {}, `נמצאו ${found.length}`), ...list(found, `תוצאות החיפוש ${term}`));
    announce(`נמצאו ${found.length} לקוחות`);
  }

  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    clearAnnounce();
    const v = input.value.trim();
    if (v.length < 2) { showErrors([input], [{ input, message: "יש להזין לפחות 2 תווים: שם, טלפון או כתובת" }]); return; }
    setError(input, "");
    guard(results, () => search(v));
  });
  input.addEventListener("input", () => { if (!input.value && board) start(); }); // the search was cleared: back to the board
  voiceOn("customers");
  liveRefresh(async () => { // an answer shows up when he comes back; never over a search
    if (!board || input.value) return;
    const before = JSON.stringify(board);
    if (JSON.stringify(await load()) !== before) start();
  });
  const term = new URLSearchParams(location.search).get("q"); // "חפש את משה" (voice) lands here with the search filled
  if (term && term.trim().length >= 2) { input.value = term.trim().slice(0, 60); form.requestSubmit(); }
  else guard(results, async () => { await load(); start(); });
}
