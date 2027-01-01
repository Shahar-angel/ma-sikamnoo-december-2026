// One customer as a card: who, what job, one status line, and two thumb buttons (the next step, WhatsApp).
// The status and the next step are the server's (GET /customers/board, services/nextstep.py): the customers screen and home only draw them.
import { el } from "./dom.js";
import { press } from "./jobactions.js";
import { msgAgain } from "./messages.js";
import { money, newWindow, q, stateTag } from "./ui.js";
import { sendWa, waLinkNode, waUrl } from "./visit.js";

function step(i, id) {
  const { customer_id: cid, work_order_id: wo } = i.ids;
  const attrs = { class: "btn primary bc-next", id, "aria-label": `${i.action.label}: ${i.full_name}` };
  if (i.action.key === "new_job") return el("a", { ...attrs, href: `/pages/open.html?${q({ customer: cid })}` }, i.action.label);
  // sending again happens right here; every other step opens its screen on the customer's page (customer.js presses the button there)
  if (i.action.key !== "resend") return el("a", { ...attrs, href: `/pages/customer.html?${q({ id: cid, do: i.action.key })}` }, i.action.label);
  const b = el("button", { type: "button", ...attrs }, i.action.label);
  return press(b, async () => {
    const link = await sendWa({ woId: wo, phone: i.phone, name: i.full_name, body: msgAgain });
    b.closest("li").querySelector(".bc-extra").replaceChildren(waLinkNode(link));
  });
}

// the state of the business in one glance: home shows all four, the board only the money (its tabs already count the people)
export function overview(b, { counts = false } = {}) {
  const n = (k) => b.items.filter((i) => i.group === k).length;
  const fig = (label, value, href) => el("li", {}, el(href ? "a" : "div", { class: "sum-fig", ...(href ? { href } : {}) }, el("span", { class: "sum-n" }, el("bdi", {}, value)), el("span", { class: "sum-l" }, label)));
  return el("ul", { class: "sum-line", "aria-label": "תמונת מצב" },
    ...(counts ? [fig("מחכים לכם", String(n("mine")), "/pages/customers.html?tab=mine"), fig("מחכים ללקוח", String(n("customer")), "/pages/customers.html?tab=customer")] : []),
    ...[["אושר בעבודות פתוחות", b.money.approved], ["ממתין לאישור", b.money.waiting]].filter(([, v]) => Number(v)).map(([l, v]) => fig(l, money(v))));
}

// wa: false where the card is only "one sentence and one button for the step" (the customers screen)
export function customerCard(i, { wa: withWa = true } = {}) {
  const wa = withWa && waUrl(i.phone, `שלום ${i.full_name}, `);
  const open = i.ids.work_order_id ? `/pages/job.html?${q({ id: i.ids.work_order_id })}` : `/pages/customer.html?${q({ id: i.id })}`;
  return el("li", { "data-id": i.id }, el("div", { class: `card bcard st-border-${i.tone}` },
    el("a", { class: "bc-open", href: open }, el("span", { class: "name" }, i.full_name), i.title ? el("span", { class: "sub" }, i.title) : null, stateTag(i.tone, i.fact?.line || i.line)), // what was forgotten, when there is something, instead of the plain state
    el("div", { class: "bc-actions" }, step(i, `next-${i.id}`),
      wa ? el("a", { class: "btn secondary bc-wa", href: wa, target: "_blank", rel: "noopener", "aria-label": `וואטסאפ אל ${i.full_name}` }, "וואטסאפ", newWindow()) : null),
    el("div", { class: "bc-extra" })));
}
