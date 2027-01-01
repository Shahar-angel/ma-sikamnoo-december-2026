// The agent's card: what it understood, in the app's own "not approved yet" style, in the page's own flow. "נכון" (or the action's own button)
// approves through POST /agent/approve; "לתקן" opens the same values as fields. The server checks everything; this file only shows it.
import { api } from "./api.js";
import { announce, clearAnnounce, el, put } from "./dom.js";
import { itemsEditor } from "./itemsedit.js";
import { LABEL, msgAddition, msgAgain, msgCompletion, msgEstimate, msgPermission, msgReschedule, msgVisit } from "./messages.js";
import { sendWa, waLinkNode } from "./visit.js";
import { bdi, newWindow } from "./ui.js";

const CHOICES = { vat_mode: [["add", "עוסק מורשה"], ["exempt", "עוסק פטור"]], visit_kind: [["diagnosis", "ביקור אבחון"], ["work", "ביקור עבודה"]] };

// the form field for one value of the card -> { node, read() }
function fieldFor(card, name, line) {
  const id = `ag-${card.id.slice(0, 8)}-${name}`, type = line.type || "text", raw = line.raw ?? "";
  if (type === "items") {
    const ed = itemsEditor(id, Array.isArray(raw) && raw.length ? raw : [{ kind: "labor", description: "", amount: "" }]);
    return { node: ed.node, read: () => ed.raw().filter((i) => i.description.trim()) };
  }
  let input;
  const select = (opts, cur) => el("select", { id }, el("option", { value: "" }, "בחרו"), ...opts.map(([v, x]) => el("option", { value: v, ...(String(cur) === v ? { selected: true } : {}) }, x)));
  if (type === "bool") input = select([["true", "כן"], ["false", "לא"]], raw);
  else if (type.startsWith("choice:")) input = select(CHOICES[name] || type.slice(7).split(",").map((v) => [v, v]), raw);
  else if (type === "text" || type === "address") input = el("textarea", { id, rows: 2, maxlength: 2000 });
  else {
    const attrs = { phone: { type: "tel", dir: "ltr" }, email: { type: "email", dir: "ltr" }, money: { type: "text", inputmode: "decimal", dir: "ltr" }, int: { type: "number", inputmode: "numeric", dir: "ltr" }, when: { type: "datetime-local", dir: "ltr" } }[type] || { type: "text" };
    input = el("input", { id, autocomplete: "off", ...attrs });
  }
  if (input.tagName !== "SELECT") input.value = type === "when" && raw ? localInput(raw) : String(raw);
  return {
    node: el("div", { class: "field" }, el("label", { for: id }, line.label), input),
    read: () => (type === "bool" ? (input.value ? input.value === "true" : null) : input.value.trim()),
  };
}
const localInput = (iso) => {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
};

// hooks: saved(done, node, card), changed(card), dropped(card), stale(card). `before` = the previous version of this card: what changed is marked, in words too.
export function cardNode(card, hooks, before = null) {
  const old = new Map((before?.lines || []).map((l) => [l.label, l.value]));
  const node = el("div", { class: "card ai agent-card", role: "group", "aria-label": `${card.title} – עוד לא אושר`, tabindex: "-1", "data-card": card.id, "data-rev": card.rev });
  const problem = el("p", { class: "warn-text", role: "alert" });
  let busy = false;
  const run = async (btn, fn) => {
    if (busy) return;
    busy = true; btn.setAttribute("aria-disabled", "true"); problem.textContent = ""; clearAnnounce();
    try { await fn(); } catch (e) { if (e.status !== 401) { problem.textContent = e.message; if (e.status === 409) hooks.stale(card, e.message); } }
    finally { busy = false; btn.removeAttribute("aria-disabled"); }
  };
  function view() {
    const rows = card.lines.map((l) => {
      const changed = before && old.get(l.label) !== l.value;
      return el("li", { class: `rrow wrap${changed ? " changed" : ""}` }, el("span", {}, l.label), el("span", {}, bdi(l.value), changed ? el("span", { class: "sr-only" }, " (עודכן)") : null));
    });
    const yes = el("button", { type: "button", class: "btn primary block", "data-yes": "" }, card.button);
    const fix = el("button", { type: "button", class: "btn secondary", "data-fix": "" }, "לתקן");
    const drop = el("button", { type: "button", class: "link", "data-drop": "" }, "לבטל את הנושא");
    if (!card.ready) yes.setAttribute("disabled", "");
    put(node, el("span", { class: "tag" }, "עוד לא אושר"), el("h2", {}, card.title), rows.length ? el("ul", { class: "receipt" }, ...rows) : null,
      card.missing.length ? el("p", { class: "warn-text", "data-missing": "" }, `חסר: ${card.missing[0].question}`) : null,
      card.sensitive && card.ready ? el("p", { class: "mut" }, "מאשרים רק בלחיצה.") : null, problem, el("div", { class: "row" }, yes, fix), drop);
    yes.addEventListener("click", () => run(yes, async () => {
      let skipped = []; try { skipped = JSON.parse(localStorage.getItem("ms.skip") || "[]"); } catch { /* nothing put off */ }
      const done = await api("/agent/approve", { method: "POST", body: { id: card.id, rev: card.rev, skipped } });
      await hooks.saved(done, node, card);
    }));
    fix.addEventListener("click", () => edit());
    drop.addEventListener("click", () => run(drop, async () => { await api(`/agent/items/${card.id}/drop`, { method: "POST", body: { rev: card.rev } }); node.remove(); hooks.dropped(card); }));
  }
  function edit() {
    const wanted = new Map(card.lines.filter((l) => l.key).map((l) => [l["key"], l]));
    for (const m of card.missing) if (m.label && !wanted.has(m["key"])) wanted.set(m["key"], { label: m.label, type: m.type, raw: "" });
    const fields = [...wanted].map(([name, line]) => [name, fieldFor(card, name, line)]);
    const save = el("button", { type: "submit", class: "btn primary block" }, "שמירת התיקון");
    const back = el("button", { type: "button", class: "link" }, "חזרה");
    const form = el("form", { class: "form", novalidate: true, method: "post" }, ...fields.map(([, f]) => f.node), problem, save, back);
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      run(save, async () => {
        const body = { rev: card.rev, fields: Object.fromEntries(fields.map(([name, f]) => [name, f.read()]).filter(([, v]) => v !== null)) };
        const r = await api(`/agent/card/${card.id}`, { method: "POST", body });
        card = r.card; node.dataset.rev = card.rev; view(); node.focus(); announce("התיקון נשמר בכרטיס. עוד לא אושר."); hooks.changed(card);
      });
    });
    back.addEventListener("click", () => { view(); node.focus(); });
    put(node, el("span", { class: "tag" }, "תיקון"), el("h2", {}, card.title), form);
    node.querySelector("input,select,textarea")?.focus();
  }
  view();
  return node;
}

// After a press: the message to the customer goes out through the same builders the screens use. The professional presses; WhatsApp opens.
export function messageBox(after) {
  const go = el("button", { type: "button", class: "btn primary block", "data-wa": "" }, "פתיחת וואטסאפ עם ההודעה", newWindow());
  const out = el("div", { class: "card agent-message", role: "group", "aria-label": "הודעה ללקוח" }, el("p", {}, "ההודעה ללקוח מוכנה. היא עוד לא נשלחה."), go);
  go.addEventListener("click", async () => {
    go.setAttribute("aria-disabled", "true");
    try {
      const id = after.work_order_id;
      const w = await api(`/work-orders/${id}`);
      const cust = await api(`/customers/${w.customer_id}`);
      const list = async (what) => (await api(`/work-orders/${id}/${what}`)).items;
      const address = w.address || cust.address;
      const body = {
        completion: async () => msgCompletion({ bill: await api(`/work-orders/${id}/bill`), title: w.title })(),
        estimate: async () => msgEstimate((await list("agreements")).find((a) => a.status === "pending"))(),
        change: async () => { const ch = (await list("changes")).find((c) => c.status === "pending"); return msgAddition({ ...ch, gross: ch.additional_amount, grand_total: (await api(`/work-orders/${id}/bill`)).grand_total })(); },
        reschedule: async () => { const a = (await list("appointments")).filter((x) => x.status === "proposed").at(-1); return msgReschedule({ ...a, oldAt: after.old, newAt: a.starts_at, address })(); }, // with the visit's price
        permission: async () => msgPermission((await list("permissions")).find((p) => p.status === "pending"))(),
        again: msgAgain, // everything that waits: sendWa writes it from the server
        visit: async () => { const a = (await list("appointments")).find((x) => x.id === after.appointment_id); return msgVisit({ kind: a.kind, starts_at: a.starts_at, address, fee_total: a.fee_total, add_vat: a.add_vat })(); },
        link: async () => ({ body: "כל הפרטים בקישור.", label: LABEL.view }),
      }[after.message];
      const link = await sendWa({ woId: id, phone: cust.phone, name: cust.full_name, body });
      out.append(waLinkNode(link));
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
    finally { go.removeAttribute("aria-disabled"); }
  });
  return out;
}
