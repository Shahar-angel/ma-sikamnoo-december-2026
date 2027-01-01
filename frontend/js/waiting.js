// What was sent to the customer and is not answered yet, as its own card in every state of the job: seen, sent again, changed or cancelled.
// An addition (also a saved one that was not sent), a request for additional work, and an estimate when the stage screen is not already the estimate's.
import { api } from "./api.js";
import { announce, el, openSheet } from "./dom.js";
import { changeSheet, lineRows, press, resendButton } from "./jobactions.js";
import { msgAddition, msgEstimate, msgPermission } from "./messages.js";
import { fmtDT, money, row, withMic } from "./ui.js";

const post = (path, body) => api(path, { method: "POST", body });

// "ביטול" asks once
function cancelButton({ id, text, question, path, saved }) {
  const b = el("button", { type: "button", class: "btn secondary block noprint", id }, text);
  b.addEventListener("click", () => {
    const yes = el("button", { type: "button", class: "btn", id: `${id}-yes` }, "כן, לבטל"), no = el("button", { type: "button", class: "btn" }, "לא, להשאיר");
    const dlg = openSheet(question, el("div", { class: "form" }, el("p", {}, "הלקוח לא יוכל לאשר את מה שבוטל."), el("div", { class: "choice" }, yes, no)), b);
    no.addEventListener("click", () => dlg.close());
    press(yes, async () => {
      try { await post(path, {}); } finally { dlg.close(); saved(); } // also after "the customer already answered": show what is there now
      announce("✓ בוטל");
    });
    no.focus();
  });
  return b;
}

function box(c, { id, record, title, body, when, buttons }) {
  const [main, ...rest] = buttons.filter(Boolean);
  return el("div", { class: "card waiting-card", role: "group", "aria-labelledby": `${id}-h` }, el("h2", { id: `${id}-h` }, title), ...body.filter(Boolean),
    when ? el("p", { class: "mut" }, when) : null,
    withMic(main, { customer_id: c.w.customer_id, work_order_id: c.w.id, record_id: record }, c.cust.full_name),
    rest.length ? el("div", { class: "row noprint" }, ...rest) : null);
}

function addition(c, ch) {
  const draft = ch.status === "draft", id = `wait-${ch.id}`;
  let send;
  if (draft) {
    const go = el("button", { type: "button", class: "btn primary block noprint", id: `${id}-send` }, "שליחה ללקוח");
    send = press(go, async () => { await post(`/changes/${ch.id}/submit`, { version: ch.version }); announce("✓ התוספת נשלחה. אפשר עכשיו לשלוח בוואטסאפ"); c.again(); });
  } else send = resendButton({ id: `${id}-again`, text: "שליחה שוב", w: c.w, cust: c.cust, body: msgAddition({ ...ch, approved_total: c.bill.total }) });
  const edit = el("button", { type: "button", class: "btn secondary block noprint", id: `${id}-edit` }, "עדכון");
  edit.addEventListener("click", () => changeSheet({ w: c.w, cust: c.cust, opener: edit, saved: c.again, edit: ch }));
  return box(c, {
    id, record: ch.id, title: draft ? "תוספת שנשמרה ועוד לא נשלחה" : "תוספת שנשלחה, מחכה לאישור הלקוח",
    body: [el("p", {}, ch.description), el("ul", { class: "receipt" }, ...(ch.items?.length ? lineRows({ ...ch, total_amount: ch.additional_amount }) : [row("סך הכול", money(ch.additional_amount), "total")]))],
    when: `${draft ? "נשמרה" : "נשלחה"} ${fmtDT(ch.updated_at || ch.created_at)}`,
    buttons: [send, edit, cancelButton({ id: `${id}-cancel`, text: "ביטול התוספת", question: "לבטל את התוספת?", path: `/changes/${ch.id}/cancel`, saved: c.again })],
  });
}

function permission(c, p) {
  const id = `wait-${p.id}`;
  return box(c, {
    id, record: p.id, title: "בקשת אישור לעבודה נוספת, מחכה ללקוח",
    body: [el("p", {}, p.permitted_scope), el("ul", { class: "receipt" }, row("עד", money(p.maximum_amount), "total"))],
    when: `נשלחה ${fmtDT(p.created_at)}`,
    buttons: [resendButton({ id: `${id}-again`, text: "שליחה שוב", w: c.w, cust: c.cust, body: msgPermission(p) }),
      cancelButton({ id: `${id}-cancel`, text: "ביטול הבקשה", question: "לבטל את הבקשה?", path: `/permissions/${p.id}/revoke`, saved: c.again })],
  });
}

function estimate(c, a) {
  const id = `wait-${a.id}`;
  return box(c, {
    id, record: a.id, title: "הצעה שנשלחה, מחכה לאישור הלקוח",
    body: [el("ul", { class: "receipt" }, ...lineRows(a))], when: `נשלחה ${fmtDT(a.created_at)}`,
    buttons: [resendButton({ id: `${id}-again`, text: "שליחה שוב", w: c.w, cust: c.cust, body: msgEstimate(a) }),
      cancelButton({ id: `${id}-cancel`, text: "ביטול ההצעה", question: "לבטל את ההצעה?", path: `/agreements/${a.id}/withdraw`, saved: c.again })],
  });
}

const open = (r) => r.status === "pending" && !(r.valid_until && Date.parse(r.valid_until) <= Date.now());

export function waitingCards(c) {
  const onEstimateScreen = c.flow.key === "estimate"; // the stage screen already shows that estimate
  return [
    ...(onEstimateScreen ? [] : (c.agreements || []).filter((a) => a.status === "pending").slice(0, 1).map((a) => estimate(c, a))),
    ...(c.changes || []).filter((x) => x.status === "pending" || x.status === "draft").map((x) => addition(c, x)),
    ...(c.permissions || []).filter(open).map((p) => permission(c, p)),
  ];
}
