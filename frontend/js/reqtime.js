// The time a customer asked for from the portal ("מועד אחר"), shown at the top of the reschedule screen with two choices:
// accept it in one tap, or offer another time (the edit controls appear). Used by the job screen and by the appointments list.
import { el } from "./dom.js";
import { bdi, fmtDT } from "./ui.js";

export const asked = (a) => a.status === "change_requested" && !!a.requested_starts_at;

// -> { node, accept, other } or null when the customer asked for nothing. `edit` is shown when "להציע מועד אחר" is pressed.
export function requestedBox(a, edit) {
  if (!asked(a)) return null;
  const accept = el("button", { type: "button", class: "btn primary block", id: "rs-accept" }, "לאשר את המועד שהלקוח ביקש");
  const other = el("button", { type: "button", class: "btn secondary block", id: "rs-other", "aria-expanded": "false", "aria-controls": edit.id }, "להציע מועד אחר");
  edit.hidden = true;
  other.addEventListener("click", () => { edit.hidden = false; other.hidden = true; accept.hidden = true; edit.querySelector("input,select,button")?.focus(); });
  const node = el("div", { class: "card ask", role: "group", "aria-labelledby": "ask-h", id: "rs-asked" }, el("h2", { id: "ask-h" }, "הלקוח ביקש מועד אחר"),
    el("p", { class: "ask-when", id: "rs-asked-when" }, bdi(fmtDT(a.requested_starts_at))),
    a.response_note ? el("p", {}, "הערת הלקוח: ", a.response_note) : null,
    el("p", { class: "mut" }, "המועד הנוכחי: ", bdi(fmtDT(a.starts_at))), accept, other);
  return { node, accept, other };
}
