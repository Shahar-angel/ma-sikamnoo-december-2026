// open.html: opening a job. The confirmed proposal arrives in sessionStorage (written after "נכון"); nothing is saved until the button here.
// Step 1: who is the customer (a match, another one, or new: never chosen automatically). Step 2: the visit (diagnosis: paid / free / none; work: set / none) and the final button.
// The final button creates, in order and idempotently: customer, job, "what was said" event, visit, DRAFT estimate; when the visit is sent for approval the estimate is submitted with it.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, showErrors, stateBox } from "./dom.js";
import { talk, proposeFlow } from "./agent.js";
import { boot, q, row, bdi } from "./ui.js";
import { msgOpened } from "./messages.js";
import { sendForApproval, waLinkNode, waOption } from "./visit.js";

const content = $("#content");
const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/; // same rule as the server
let draft = null;
try { draft = JSON.parse(sessionStorage.getItem("ms.open")); } catch { draft = null; }



const fixBtn = () => { // back to the sentence: nothing was saved yet
  const b = el("button", { type: "button", class: "link", id: "fix-open" }, "לתקן");
  b.addEventListener("click", () => { $("#h1").textContent = "פתיחת עבודה"; talk(content, proposeFlow(), { text: draft.prefill.description || "" }); });
  return b;
};
const post = (path, body) => api(path, { method: "POST", body });
const radio = (name, i, value, label, sub) => el("div", { class: "opt" }, el("input", { type: "radio", name, id: `${name}${i}`, value }), el("label", { for: `${name}${i}` }, label, sub ? el("span", { class: "sub" }, " · " + sub) : null));

const KINDS = { part: "חלק", labor: "עבודה", other: "אחר" };
// everything the sentence said, as rows: problem, address, items with their amounts, VAT, the visit. No sums here: the engine adds them once the estimate is saved.
function said(p) {
  const rows = [row("בעיה", p.title || "לא נאמר")];
  if (p.address) rows.push(row("כתובת", p.address));
  if (p.internal_note) rows.push(row("הערה פנימית", p.internal_note));
  for (const i of p.items || []) rows.push(row(`${KINDS[i.kind] || i.kind}: ${i.description}`, bdi(`₪${i.amount}`)));
  if ((p.items || []).length) rows.push(row("מע\"מ", p.add_vat ? "יתווסף" : "לא יתווסף"), row("הצעת מחיר", "טיוטה, עוד לא אושרה על ידי הלקוח"));
  if (draft.work) rows.push(row("ביקור עבודה", bdi(draft.work.local)));
  if (draft.diagnosis) rows.push(row("ביקור אבחון", bdi(draft.diagnosis.local)));
  return el("ul", { class: "receipt" }, ...rows);
}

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
  const dupBox = el("div", { id: "dup-box" });
  form.append(fs, fresh, finder, dupBox, go);
  content.replaceChildren(
    el("div", { class: "card ai" }, el("span", { class: "tag" }, "אושר: מה לפתוח"), said(p), fixBtn()),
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
    try { // the same phone may be the same customer: a warning with two buttons, never a block (a family can share one number)
      dupBox.replaceChildren();
      const dup = (await api(`/customers?${q({ q: phone.value.trim() })}`)).items;
      const mine = { full_name: name.value.trim(), phone: phone.value.trim(), address: addr.value.trim() };
      if (dup.length) {
        const pickBtns = dup.slice(0, 3).map((c, i) => { const b = el("button", { type: "button", class: "btn secondary", id: `dup-pick${i}` }, `לבחור את ${c.full_name}`); b.addEventListener("click", () => step2({ id: c.id, label: c.full_name })); return b; });
        const other = el("button", { type: "button", class: "btn secondary", id: "dup-new" }, "זה לקוח אחר, ליצור בכל זאת");
        other.addEventListener("click", () => step2({ fresh: mine, label: mine.full_name }));
        dupBox.append(el("div", { class: "warn", id: "dup-warn", role: "group", "aria-labelledby": "dup-t", tabindex: "-1" }, el("p", { id: "dup-t" }, `כבר קיים לקוח עם הטלפון הזה: ${dup.map((c) => c.full_name).join(", ")}. מה לעשות?`), el("div", { class: "row" }, ...pickBtns, other)));
        announce("כבר קיים לקוח עם הטלפון הזה. בחרו אותו, או צרו לקוח אחר בכל זאת.", { error: true });
        dupBox.querySelector("#dup-warn").focus();
        return;
      }
      step2({ fresh: mine, label: mine.full_name });
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
  fs.querySelector("input")?.focus();
}

function step2(who) {
  const d = draft.diagnosis, w = draft.work, p = draft.prefill, v = d || w;
  const visitRow = v ? el("p", {}, d ? `ביקור אבחון: ${d.local}${d.net_amount ? `, בתשלום ₪${d.net_amount}${d.add_vat ? " + מע\"מ" : ""}` : ", בלי תשלום"}` : `ביקור עבודה: ${w.local}`)
    : el("p", { class: "warn" }, "לא נקבע מועד לביקור");
  const phone = who.fresh?.phone || "";
  const wa = waOption({ phone, hasVisit: !!v, id: "wa" });
  if (who.id) api(`/customers/${who.id}`).then((c) => { who.phone = c.phone; wa.update(!!v, c.phone); }).catch(() => {}); // an existing customer: the phone is read from the card
  const go = el("button", { type: "submit", class: "btn primary block", id: "go2" }, "פתיחת העבודה");
  const back = el("button", { type: "button", class: "link" }, "חזרה לבחירת הלקוח");
  back.addEventListener("click", step1);
  const form = el("form", { class: "form", novalidate: true, method: "post" }, visitRow, wa.node, go, back);
  content.replaceChildren(el("div", { class: "card" }, el("span", { class: "tag" }, "לקוח"), el("p", {}, who.label), said(p)), form);
  $("#h1").textContent = d ? "ביקור אבחון" : "סיכום ופתיחה";
  go.focus();
  let busy = false;
  const made = {}; // what already exists, so a retry after a failure never creates it twice
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    busy = true; go.setAttribute("aria-disabled", "true"); clearAnnounce();
    const sendWa = wa.on;
    try {
      made.customer ||= who.id || (await post("/customers", who.fresh)).id;
      made.wo ||= (await post("/work-orders", { customer_id: made.customer, title: p.title || "עבודה חדשה", ...(p.description ? { description: p.description } : {}), ...(p.address || who.fresh?.address ? { address: p.address || who.fresh.address } : {}) })).id;
      if (!made.open) { await api(`/work-orders/${made.wo}`, { method: "PATCH", body: { status: "open" } }); made.open = true; } // a visit needs an open job
      if (p.description && !made.said) { await post(`/work-orders/${made.wo}/events`, { event_type: "system", description: p.description, source_type: "original", source_reference: "opening", visibility: "internal" }); made.said = true; } // "מה נאמר בפתיחה": the first line of the timeline
      if (p.internal_note && !made.note) { await post(`/work-orders/${made.wo}/events`, { event_type: "system", description: p.internal_note, source_type: "original", source_reference: "opening_note", visibility: "internal" }); made.note = true; } // for the professional only: never customer-visible
      if (v && !made.appt) made.appt = await post(`/work-orders/${made.wo}/appointments`, w ? { kind: "work", starts_at: w.starts_at } : { kind: "diagnosis", starts_at: d.starts_at, ...(d.net_amount ? { net_amount: d.net_amount, add_vat: d.add_vat } : {}) });
      if ((p.items || []).length && !made.estRow) { made.estRow = await post(`/work-orders/${made.wo}/agreements`, { items: p.items, add_vat: p.add_vat, is_estimate: true, terms: "הערכת מחיר שנאמרה בפתיחה. עוד לא אושרה על ידי הלקוח." }); made.est = made.estRow.id; } // a DRAFT until the visit is sent
      sessionStorage.removeItem("ms.open");
      if (sendWa && made.appt && !made.link) {
        try {
          if (made.estRow && !made.submitted) { await post(`/agreements/${made.est}/submit`, { version: made.estRow.version }); made.submitted = true; } // the customer sees the estimate with the visit
          made.link = await sendForApproval({ woId: made.wo, phone: who.phone || phone, name: who.fresh?.full_name || who.label, appt: made.appt, address: p.address || who.fresh?.address, message: msgOpened({ title: p.title || "עבודה חדשה", address: p.address || who.fresh?.address, visit: made.appt, items: made.submitted ? p.items : [], total: made.submitted ? made.estRow.total_amount : null }) });
        } catch (e) { made.waError = e.message; }
      }
      done(made);
    } catch (e) {
      if (e.status === 401) return;
      announce(made.wo ? `${e.message} העבודה כבר נפתחה, אפשר לנסות שוב לשמור את השאר.` : e.message, { error: true });
    } finally { busy = false; go.removeAttribute("aria-disabled"); }
  });
}

function done(made) {
  $("#h1").textContent = "העבודה נפתחה";
  content.replaceChildren(el("div", { class: "card" }, el("span", { class: "tag" }, "✓ נשמר"), el("p", {}, (made.appt ? "העבודה נפתחה והביקור נקבע. " : "העבודה נפתחה. ") + (made.est ? (made.submitted ? "הצעת המחיר נשלחה ללקוח לאישור. " : "הצעת המחיר נשמרה כטיוטה. ") : "") + (made.link ? "וואטסאפ נפתח עם הודעה ללקוח, הביקור ממתין לאישור שלו." : "הלקוח עוד לא רואה כלום.")),
    made.waError ? el("p", { class: "error" }, `הקישור ללקוח לא נוצר: ${made.waError}. אפשר לשלוח מכרטיס הלקוח.`) : null,
    made.appt ? null : el("p", { class: "warn" }, "לא נקבע מועד לביקור")),
    made.link ? waLinkNode(made.link) : null,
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
