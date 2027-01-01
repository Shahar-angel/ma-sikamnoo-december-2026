// customers.html: finding a customer fast. One field (typed or said) that filters while typing, with four quick buttons on every hit. With nothing in
// it: only who really waits for the professional, and everybody else folded under "כל הלקוחות". The status line and the step are the server's.
import { api } from "./api.js";
import { announce, el, put, stateBox } from "./dom.js";
import { micIcon } from "./agent.js";
import { attachMic, canRecord } from "./voice.js";
import { customerCard } from "./board.js";
import { find } from "./find.js";
import { boot, guard, liveRefresh, newWindow, q, redraw } from "./ui.js";
import { waUrl } from "./visit.js";

const MINE = 5, HITS = 10, PAGE = 10;
const FILTERS = [["", "הכול"], ["customer", "מחכים ללקוח"], ["work", "בעבודה"], ["done", "הסתיימו"]];
const ICONS = {
  call: "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z",
  wa: "M4 20l1.5-4A8 8 0 1 1 9 19.5zM9 9.5c0 3 2.5 5.5 5.5 5.5",
  nav: "M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21zM12 7.5v4M10 9.5h4",
  file: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
};

const params = new URLSearchParams(location.search);
let board = null, allOpen = params.has("show") || params.has("tab"), filter = params.get("show") || params.get("tab") || "";
if (!FILTERS.some(([k]) => k === filter)) filter = "";

if (boot("customers")) init();

function icon(d) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
  p.setAttribute("d", d); s.append(p);
  return s;
}
const line = (c) => [c.title, c.fact?.line || c.line].filter(Boolean).join(" · ");
// the file: the open (or just finished) job, else the customer's card
const card = (c) => (c.ids.work_order_id ? `/pages/job.html?${q({ id: c.ids.work_order_id })}` : `/pages/customer.html?${q({ id: c.id })}`);

function quick(c, kind, label, href, outside) {
  return el("a", { class: `q-${kind}`, href, "aria-label": `${label}: ${c.full_name}`, ...(outside ? { target: "_blank", rel: "noopener" } : {}) }, icon(ICONS[kind]), el("span", {}, label), outside ? newWindow() : null);
}
function hit(c) {
  const wa = waUrl(c.phone, `שלום ${c.full_name}, `);
  return el("li", { "data-id": c.id }, el("div", { class: "card hit" }, el("h3", { class: "name" }, c.full_name), el("p", { class: "sub" }, line(c)),
    el("div", { class: "quick" },
      c.phone ? quick(c, "call", "חיוג", `tel:${c.phone.replace(/[^+\d]/g, "")}`) : null,
      wa ? quick(c, "wa", "וואטסאפ", wa, true) : null,
      c.address ? quick(c, "nav", "ניווט", `https://www.google.com/maps/search/?${q({ api: 1, query: c.address })}`, true) : null,
      quick(c, "file", "תיק", card(c)))));
}

// a list shown a page at a time
function paged(items, draw, cls, label, size) {
  const ul = el("ul", { class: cls, "aria-label": label }), more = el("button", { type: "button", class: "btn secondary block" }, "הצגת עוד");
  let n = 0;
  const page = () => { ul.append(...items.slice(n, n + size).map(draw)); n += size; more.hidden = n >= items.length; };
  more.addEventListener("click", () => { const before = ul.children.length; page(); ul.children[before]?.querySelector("a, button")?.focus(); });
  page();
  return [ul, more];
}

function init() {
  const content = document.getElementById("content");
  const input = el("input", { id: "q", name: "q", type: "search", maxlength: 200, autocomplete: "off", enterkeyhint: "search", placeholder: "שם, טלפון, כתובת" });
  const form = el("form", { class: "find", role: "search", novalidate: true, method: "post" }, el("label", { for: "q", class: "sr-only" }, "חיפוש לקוח: שם, טלפון, כתובת או עבודה"));
  const row = el("div", { class: "row" }, input);
  if (canRecord()) {
    const mic = el("button", { type: "button", class: "btn secondary mic-btn", id: "q-mic", "aria-label": "הקלטה: חיפוש לקוח" }, micIcon(), "הקלטה");
    attachMic(mic, (v) => { input.value = v; show(); }); // what was said runs at once
    row.append(mic);
  }
  form.append(row);
  const count = el("p", { class: "sr-only", role: "status" }), results = el("div", { id: "results", class: "form" });
  content.replaceChildren(form, count, results);

  let typed = 0, told = 0;
  const show = () => {
    clearTimeout(typed); clearTimeout(told);
    if (!board) return;
    const term = input.value.trim();
    if (!term) { count.textContent = ""; calm(results); return; }
    const found = find(board.items, term);
    const said = found.length === 1 ? "נמצא לקוח אחד" : found.length ? `נמצאו ${found.length} לקוחות` : "לא נמצא לקוח כזה";
    told = setTimeout(() => { count.textContent = said; }, 600); // not on every letter
    if (found.length) { results.replaceChildren(el("h2", { class: "sr-only" }, said), ...paged(found, hit, "found", said, HITS)); return; }
    const open = el("a", { class: "btn primary block", id: "new-named", href: "/pages/open.html" }, `עבודה חדשה עבור ${term.slice(0, 60)}`);
    open.addEventListener("click", () => { try { sessionStorage.setItem("ms.draft.propose", term.slice(0, 120)); sessionStorage.removeItem("ms.open"); } catch { /* the sentence is then typed again */ } });
    results.replaceChildren(stateBox("empty", "לא נמצא לקוח כזה."), open);
  };
  input.addEventListener("input", () => { clearTimeout(typed); typed = setTimeout(show, 150); });
  form.addEventListener("submit", (ev) => { ev.preventDefault(); show(); });

  const load = async () => (board = await api("/customers/board"));
  const term = params.get("q"); // "חפש את משה" (said on home) lands here with the search filled
  if (term) input.value = term.slice(0, 200);
  guard(results, async () => { await load(); show(); });
  liveRefresh(async () => { // an answer shows up by itself; never over a search
    if (!board || input.value) return;
    const before = board;
    if (JSON.stringify(await load()) === JSON.stringify(before)) return;
    if (!redraw(show)) { board = before; return false; }
  });
}

// nothing typed: who waits for the professional, then everybody
function calm(box) {
  if (!board.items.length) {
    put(box, stateBox("empty", "אין עדיין לקוחות. לקוח נוסף כשפותחים עבודה."), el("a", { class: "btn primary block", href: "/pages/open.html" }, "פתיחת עבודה ראשונה"));
    return;
  }
  const mine = board.items.filter((i) => i.group === "mine");
  const everybody = [...board.items].sort((a, b) => a.full_name.localeCompare(b.full_name, "he"));
  const list = el("div", { class: "form" });
  const filters = el("div", { class: "filters", role: "group", "aria-label": "סינון לפי מצב" }, ...FILTERS.map(([key, label]) => {
    const b = el("button", { type: "button", "data-filter": key || "all", "aria-pressed": String(filter === key) }, label);
    b.addEventListener("click", () => { filter = key; for (const x of filters.children) x.setAttribute("aria-pressed", String(x === b)); fill(); });
    return b;
  }));
  const fill = () => {
    const some = everybody.filter((i) => !filter || i.group === filter);
    if (!some.length) { list.replaceChildren(el("p", { class: "mut" }, "אין לקוחות במצב הזה.")); return; }
    list.replaceChildren(...paged(some, (c) => el("li", { "data-id": c.id }, el("a", { class: "item", href: card(c) }, el("span", { class: "name" }, c.full_name), el("span", { class: "sub" }, line(c)))), "list all-list", "הלקוחות לפי שם", PAGE));
  };
  const all = el("details", { class: "disc", id: "all", ...(allOpen ? { open: true } : {}) }, el("summary", {}, `כל הלקוחות (${everybody.length})`), el("div", { class: "disc-body" }, filters, list));
  all.addEventListener("toggle", () => { allOpen = all.open; });
  fill();
  put(box,
    mine.length ? el("h2", { id: "mine-h" }, "מחכים לכם") : el("p", { class: "mut", id: "none-waiting" }, "אין כרגע מי שמחכה לכם."),
    mine.length ? el("ul", { class: "list mine-list", "aria-labelledby": "mine-h" }, ...mine.slice(0, MINE).map((i) => customerCard(i, { wa: false }))) : null,
    all);
}
