// open.html: opening a job. The confirmed proposal arrives in sessionStorage (written after "נכון"); nothing is saved until the button here.
// Step 1: who is the customer (a match, another one, or new: never chosen automatically). Step 2: the diagnosis visit (paid, free, none). Then: customer, job, visit.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, showErrors, stateBox } from "./dom.js";
import { talk, proposeFlow } from "./agent.js";
import { boot, q } from "./ui.js";

const content = $("#content");
const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/; // same rule as the server
let draft = null;
try { draft = JSON.parse(sessionStorage.getItem("ms.open")); } catch { draft = null; }



const post = (path, body) => api(path, { method: "POST", body });
const radio = (name, i, value, label, sub) => el("div", { class: "opt" }, el("input", { type: "radio", name, id: `${name}${i}`, value }), el("label", { for: `${name}${i}` }, label, sub ? el("span", { class: "sub" }, " · " + sub) : null));

function step1() {
  const p = draft.prefill, matches = draft.matches || [];
  const extra = []; // customers found by the search box
  const err = el("span", { class: "error", id: "who-err" });
  const fs = el("fieldset", { class: "choices", "aria-describedby": "who-err" }, el("legend", {}, "מי הלקוח?"));
  const form = el("form", { class: "form", novalidate: true, method: "post" });
  const name = el("input", { id: "c-name", name: "name", type: "text", maxlength: 120, autocomplete: "off", value: p.customer_name || "" });
  const phone = el("input", { id: "c-phone", name: "phone", type: "tel", dir: "ltr", maxlength: 30, inputmode: "tel", autocomplete: "off", value: p.customer_phone || "" });
  const addr = el("input", { id: "c-addr", name: "addr", type: "text", maxlength: 300, autocomplete: "off", value: p.address || "" });
  const field = (input, label) => el("div", { class: "field" }, el("label", { for: input.id }, label), input, el("span", { class: "error", id: input.id + "-err" }));
  const fresh = el("div", { id: "new-fields", hidden: true }, field(name, "שם הלקוח"), field(phone, "טלפון"), field(addr, "כתובת"));
  const search = el("input", { id: "c-search", type: "search", maxlength: 60, autocomplete: "off", "aria-describedby": "c-search-hint" });
  const found = el("div", { id: "found" });
  const finder = el("div", { class: "field" }, el("label", { for: "c-search" }, "לקוח אחר שכבר קיים"), el("span", { class: "hint", id: "c-search-hint" }, "שם, טלפון או כתובת"), search,
    el("button", { type: "button", class: "btn secondary", id: "c-find" }, "חיפוש"), found);
  let n = 0;
  const add = (c) => { const r = radio("who", n++, c.id, c.full_name, c.address); fs.insertBefore(r, newOpt); return r; };
  const newOpt = radio("who", 99, "new", "לקוח חדש", p.customer_name || "");
  fs.append(newOpt, err);
  for (const m of matches) add(m);
  fs.addEventListener("change", () => { fresh.hidden = fs.querySelector("input:checked")?.value !== "new"; });
  const go = el("button", { type: "submit", class: "btn primary block", id: "go1" }, "המשך");
  form.append(fs, fresh, finder, go);
  content.replaceChildren(
    el("div", { class: "card ai" }, el("span", { class: "tag" }, "אושר: מה לפתוח"), el("ul", { class: "receipt" },
      el("li", { class: "rrow" }, el("span", {}, "בעיה"), el("span", {}, p.title || "ללא כותרת")), p.address ? el("li", { class: "rrow" }, el("span", {}, "כתובת"), el("span", {}, p.address)) : null)),
    form);
  $("#h1").textContent = "פתיחת עבודה";

  $("#c-find").addEventListener("click", async () => {
    const v = search.value.trim();
    if (v.length < 2) { found.replaceChildren(el("p", { class: "error" }, "יש להזין לפחות 2 תווים")); announce("יש להזין לפחות 2 תווים", { error: true }); search.focus(); return; }
    try {
      const out = await api(`/customers?${q({ q: v })}`);
      found.replaceChildren();
      if (!out.items.length) { found.append(el("p", { class: "mut" }, "לא נמצא לקוח כזה.")); announce("לא נמצא לקוח כזה"); return; }
      for (const c of out.items) if (!fs.querySelector(`input[value="${c.id}"]`)) add(c);
      announce(`נמצאו ${out.items.length} לקוחות. בחרו אחד מהרשימה למעלה.`);
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
  });

  let busy = false;
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    clearAnnounce();
    const pick = fs.querySelector("input:checked")?.value;
    err.textContent = "";
    if (!pick) { err.textContent = "בחרו לקוח קיים או לקוח חדש"; announce("בחרו לקוח קיים או לקוח חדש", { error: true }); fs.querySelector("input").focus(); return; }
    if (pick !== "new") { step2({ id: pick, label: fs.querySelector("input:checked + label").textContent }); return; }
    const errors = [];
    if (!name.value.trim()) errors.push({ input: name, message: "יש להזין שם" });
    if (!PHONE_RE.test(phone.value.trim())) errors.push({ input: phone, message: "יש להזין טלפון תקין, למשל 050-1234567" });
    if (!addr.value.trim()) errors.push({ input: addr, message: "יש להזין כתובת" });
    showErrors([name, phone, addr], errors);
    if (errors.length) return;
    busy = true; go.setAttribute("aria-disabled", "true");
    try { // the same phone is the same customer, until the professional says otherwise by choosing it
      const dup = (await api(`/customers?${q({ q: phone.value.trim() })}`)).items;
      if (dup.length) {
        for (const c of dup) if (!fs.querySelector(`input[value="${c.id}"]`)) add(c);
        showErrors([name, phone, addr], [{ input: phone, message: `כבר קיים לקוח עם הטלפון הזה: ${dup[0].full_name}. בחרו אותו ברשימה, או שנו את הטלפון` }]);
        return;
      }
      step2({ fresh: { full_name: name.value.trim(), phone: phone.value.trim(), address: addr.value.trim() }, label: name.value.trim() });
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
  fs.querySelector("input")?.focus();
}

function step2(who) {
  const d = draft.diagnosis, p = draft.prefill;
  const fs = el("fieldset", { class: "choices" }, el("legend", {}, d ? `ביקור אבחון: ${d.local}` : "ביקור אבחון"));
  const opts = [];
  if (d && d.net_amount) opts.push(["paid", `בתשלום: ₪${d.net_amount}${d.add_vat ? " + מע\"מ" : ""}`]);
  if (d) opts.push(["free", "בלי תשלום"]);
  opts.push(["none", "בלי ביקור אבחון"]);
  opts.forEach(([v, t], i) => { const r = radio("visit", i, v, t); fs.append(r); });
  fs.querySelector(`input[value="${d ? (d.net_amount ? "paid" : "free") : "none"}"]`).checked = true; // what the confirmed proposal said
  const go = el("button", { type: "submit", class: "btn primary block", id: "go2" }, "פתיחת העבודה");
  const back = el("button", { type: "button", class: "link" }, "חזרה לבחירת הלקוח");
  back.addEventListener("click", step1);
  const form = el("form", { class: "form", novalidate: true, method: "post" }, fs, go, back);
  content.replaceChildren(el("div", { class: "card" }, el("span", { class: "tag" }, "לקוח"), el("p", {}, who.label)), form);
  $("#h1").textContent = "ביקור אבחון";
  fs.querySelector("input:checked").focus();
  let busy = false;
  const made = {}; // what already exists, so a retry after a failure never creates it twice
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    busy = true; go.setAttribute("aria-disabled", "true"); clearAnnounce();
    const visit = fs.querySelector("input:checked").value;
    try {
      made.customer ||= who.id || (await post("/customers", who.fresh)).id;
      made.wo ||= (await post("/work-orders", { customer_id: made.customer, title: p.title || "עבודה חדשה", ...(p.description ? { description: p.description } : {}), ...(p.address || who.fresh?.address ? { address: p.address || who.fresh.address } : {}) })).id;
      if (!made.open) { await api(`/work-orders/${made.wo}`, { method: "PATCH", body: { status: "open" } }); made.open = true; } // a visit needs an open job
      if (visit !== "none" && !made.appt) made.appt = (await post(`/work-orders/${made.wo}/appointments`, { kind: "diagnosis", starts_at: d.starts_at, ...(visit === "paid" ? { net_amount: d.net_amount, add_vat: d.add_vat } : {}) })).id;
      sessionStorage.removeItem("ms.open");
      done(made);
    } catch (e) {
      if (e.status === 401) return;
      announce(made.wo ? `${e.message} העבודה כבר נפתחה, אפשר לנסות שוב לקבוע את הביקור.` : e.message, { error: true });
    } finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
}

function done(made) {
  $("#h1").textContent = "העבודה נפתחה";
  content.replaceChildren(el("div", { class: "card" }, el("span", { class: "tag" }, "✓ נשמר"), el("p", {}, made.appt ? "העבודה נפתחה וביקור האבחון נקבע. הלקוח עוד לא רואה כלום." : "העבודה נפתחה.")),
    el("a", { class: "btn primary block", href: `/pages/job.html?${q({ id: made.wo })}` }, "לתיק העבודה"),
    el("a", { class: "btn secondary block", href: `/pages/customer.html?${q({ id: made.customer })}` }, "לכרטיס הלקוח"));
  announce("✓ העבודה נפתחה");
  $("#h1").setAttribute("tabindex", "-1"); $("#h1").focus();
}

// started last: every const above is initialised before the first screen runs
if (boot("open")) {
  if (!draft || !draft.prefill) talk(content, proposeFlow()); // opened directly: start from the sentence
  else step1();
}
