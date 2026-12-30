// Tiny DOM helpers. Dynamic text only ever goes in through textContent / text nodes: no HTML strings are ever parsed.

// el("p", {class: "mut", id: "x", "aria-live": "polite"}, "text", childNode, ...). Props starting with "on" are refused.
export function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) throw new Error("no inline handlers");
    n.setAttribute(k, v === true ? "" : String(v));
  }
  n.append(...kids.flat().filter((x) => x != null && x !== false).map((x) => (x instanceof Node ? x : document.createTextNode(String(x)))));
  return n;
}

export const $ = (sel, root = document) => root.querySelector(sel);

// replaceChildren, but a null or false child is skipped (replaceChildren would print the word "null")
export const put = (node, ...kids) => node.replaceChildren(...kids.filter((k) => k != null && k !== false));

export function text(node, s) { node.textContent = s ?? ""; return node; }

// Live regions live in the page shell (present before any text enters). Announcing never moves focus.
export function announce(msg, { error = false } = {}) {
  const ok = live("status"), err = live("alert"); // a modal sheet makes the page behind it inert, so its messages go to the sheet's own live regions
  (error ? ok : err).textContent = "";
  const target = error ? err : ok;
  target.textContent = "";
  // a tick lets a repeated identical message be read again
  if (!error) { clearTimeout(waiting); waiting = setTimeout(() => { target.textContent = msg; }, 30); } else setTimeout(() => { target.textContent = msg; }, 30);
}
let waiting = 0; // a status message still waiting for its tick must not appear after clearAnnounce() (a stale "מבינים…" would land under the card and push its buttons); errors keep their tick, load() clears right after one

const live = (kind) => { const dlg = document.querySelector("dialog[open]"); return (dlg && dlg.querySelector(`.sheet-live-${kind}`)) || $(`#${kind}`); };
export function clearAnnounce() { clearTimeout(waiting); for (const k of ["status", "alert"]) live(k).textContent = ""; }

// Focus helpers. h1 and main carry tabindex=-1 so they can take focus programmatically.
export function focusHeading() { const h = $("h1"); if (h) { h.setAttribute("tabindex", "-1"); h.focus(); } }
export function focusEl(n) { if (n) n.focus(); }

// ---- form fields ----
export function setError(input, message) {
  // looked up in the input's own tree, not the document: a form is filled before it is attached
  const part = (kind) => input.getRootNode().querySelector("#" + CSS.escape(`${input.id}-${kind}`));
  const err = part("err");
  err.textContent = message || "";
  if (message) { input.setAttribute("aria-invalid", "true"); input.setAttribute("aria-describedby", [part("hint") ? `${input.id}-hint` : "", `${input.id}-err`].join(" ").trim()); }
  else { input.removeAttribute("aria-invalid"); const h = part("hint"); if (h) input.setAttribute("aria-describedby", h.id); else input.removeAttribute("aria-describedby"); }
}

// Errors are { input, message }; the first gets focus, every one is linked with aria-describedby.
// A summary goes to the alert region so a screen reader hears it without hunting for the field.
export function showErrors(inputs, errors, general) {
  for (const i of inputs) setError(i, "");
  for (const e of errors) setError(e.input, e.message);
  if (errors.length) { errors[0].input.focus(); announce(errors.length === 1 ? errors[0].message : `יש ${errors.length} שדות לתיקון. ${errors[0].message}`, { error: true }); }
  else if (general) announce(general, { error: true });
}

// ---- states: loading, empty, error, offline ----
export function stateBox(kind, message, onRetry) {
  const box = el("div", { class: `state ${kind}` });
  if (kind === "loading") box.append(el("div", { class: "spinner", "aria-hidden": "true" }));
  box.append(el("p", { class: "state-t" }, message));
  if (onRetry) { const b = el("button", { type: "button", class: "btn secondary" }, "לנסות שוב"); b.addEventListener("click", onRetry); box.append(b); }
  return box;
}

// ---- bottom sheet: modal <dialog>. Focus is trapped and Esc closes (browser), focus returns to the opener (here). ----
export function openSheet(title, content, opener) {
  const id = "sheet-title";
  const close = el("button", { type: "button", class: "link" }, "סגירה");
  const dlg = el("dialog", { class: "sheet", "aria-labelledby": id },
    el("div", { class: "sheet-body" }, el("div", { class: "sheet-head" }, el("h2", { id }, title), close),
      el("p", { class: "msg sheet-live-status", role: "status" }), el("p", { class: "msg error sheet-live-alert", role: "alert" }), content));
  const done = () => { dlg.close(); };
  let popped = false; // closed by the browser's back button (the entry is already gone) or by itself (the entry it added is taken back)
  const sid = `${Date.now()}-${Math.random()}`;
  history.pushState({ ...history.state, sheet: sid }, "");
  const onPop = () => { if (dlg.open && history.state?.sheet !== sid) { popped = true; dlg.close(); } };
  addEventListener("popstate", onPop);
  close.addEventListener("click", done);
  dlg.addEventListener("click", (e) => { if (e.target === dlg) done(); }); // backdrop click
  dlg.addEventListener("keydown", (e) => { // explicit trap: Tab wraps inside the sheet instead of leaving the page
    if (e.key !== "Tab") return;
    const f = [...dlg.querySelectorAll("button,a[href],input,select,textarea")].filter((n) => !n.disabled);
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
  dlg.addEventListener("close", () => { removeEventListener("popstate", onPop); dlg.remove(); (opener || document.body).focus(); if (!popped && history.state?.sheet === sid) history.back(); });
  document.body.append(dlg);
  dlg.showModal();
  close.focus();
  return dlg;
}
