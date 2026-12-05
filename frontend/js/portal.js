// portal.html#<token>: the customer's page. No login: the link is the key (sent as X-Portal-Token, never in a URL that is requested, never stored).
// It shows the business, each visit (time, address, type, status) and the answer: "מאשר" / "מועד אחר" (a time) / "לא מתאים".
import { ApiError, MSG, readJson, send } from "./api.js";
import { $, announce, clearAnnounce, el, showErrors, stateBox } from "./dom.js";
import { APPT_KIND, bdi, fmtDT, guard } from "./ui.js";
import { toInstant } from "./visit.js";

const token = decodeURIComponent(location.hash.slice(1));
history.replaceState(null, "", location.pathname + location.search); // the token stays in this variable only, not in the address bar or history
const content = $("#content");
const STATUS = { proposed: "ממתין לתשובה שלכם", confirmed: "אישרתם", declined: "דחיתם", change_requested: "ביקשתם מועד אחר", cancelled: "בוטל" };
const BAD_LINK = "הקישור פג תוקף או אינו תקין. בקשו מבעל המקצוע קישור חדש.";

async function call(path, method = "GET", body) {
  const res = await send(window.MS_CONFIG.apiBase + path, { method, body, headers: { "X-Portal-Token": token } });
  const data = await readJson(res);
  if (res.ok) return data;
  const e = data && data.error;
  if (res.status === 404 || res.status === 401) throw new ApiError(res.status, "bad_link", BAD_LINK, { badLink: true });
  if (res.status === 409) throw new ApiError(409, (e && e.code) || "conflict", "הביקור עודכן בינתיים. הצגנו את המצב העדכני.", { refetch: true });
  throw new ApiError(res.status, (e && e.code) || "http_error", (e && typeof e.message === "string" && e.message) || MSG.generic);
}

async function load(message) {
  let v;
  try { v = await call("/portal"); } catch (e) {
    if (e.badLink) { content.replaceChildren(stateBox("error", e.message)); announce(e.message, { error: true }); return; }
    throw e; // a network loss or a server error: guard() shows it with "לנסות שוב"
  }
  const prof = v.professional || {}, biz = prof.business_name || prof.full_name || "בעל המקצוע";
  const visits = v.appointments.filter((a) => a.status !== "cancelled");
  content.replaceChildren(
    el("div", { class: "card", role: "group", "aria-labelledby": "biz-h" }, el("h2", { id: "biz-h" }, biz), prof.phone ? el("p", {}, "טלפון: ", el("a", { href: `tel:${prof.phone.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, prof.phone)) : null,
      el("p", { class: "mut" }, v.work_order?.title || "")),
    ...(visits.length ? visits.map((a) => visit(a, v)) : [stateBox("empty", "אין כרגע ביקורים להצגה.")]));
  if (message) announce(message);
}

function visit(a, v) {
  const where = a.location || v.work_order?.address || "";
  const card = el("div", { class: "card portal-visit", role: "group", "aria-labelledby": `v-${a.id}` },
    el("h2", { id: `v-${a.id}` }, APPT_KIND[a.kind] || "ביקור"),
    el("ul", { class: "receipt" }, el("li", { class: "rrow" }, el("span", {}, "מועד"), bdi(fmtDT(a.starts_at))), where ? el("li", { class: "rrow" }, el("span", {}, "כתובת"), el("span", {}, where)) : null,
      el("li", { class: "rrow" }, el("span", {}, "מצב"), el("span", {}, STATUS[a.status] || a.status))),
    a.requested_starts_at ? el("p", {}, "ביקשתם: ", bdi(fmtDT(a.requested_starts_at))) : null);
  const can = new Set(a.actions || []);
  if (!can.size) return card;
  const ok = el("button", { type: "button", class: "btn", id: `ok-${a.id}` }, "מאשר"), other = el("button", { type: "button", class: "btn secondary", id: `other-${a.id}` }, "מועד אחר"), no = el("button", { type: "button", class: "btn secondary", id: `no-${a.id}` }, "לא מתאים");
  const date = el("input", { id: `d-${a.id}`, name: "d", type: "date" }), time = el("input", { id: `t-${a.id}`, name: "t", type: "time" });
  const field = (i, t) => el("div", { class: "field" }, el("label", { for: i.id }, t), i, el("span", { class: "error", id: i.id + "-err" }));
  const send2 = el("button", { type: "button", class: "btn primary block" }, "שליחת המועד");
  const picker = el("div", { class: "form", hidden: true }, field(date, "מועד מתאים: תאריך"), field(time, "שעה"), send2);
  card.append(el("div", { class: "row" }, ...[can.has("confirm") && ok, can.has("other_time") && other, can.has("decline") && no].filter(Boolean)), picker);
  let busy = false;
  const answer = async (response, extra = {}) => {
    if (busy) return;
    busy = true; clearAnnounce();
    for (const b of [ok, other, no, send2]) b.setAttribute("aria-disabled", "true");
    try {
      await call(`/portal/appointments/${a.id}/response`, "POST", { version: a.version, view_hash: a.view_hash, response, ...extra });
      await load("✓ התשובה נשלחה. תודה!");
    } catch (e) {
      if (e.badLink) { content.replaceChildren(stateBox("error", e.message)); announce(e.message, { error: true }); return; }
      if (e.refetch) { await load(); announce(e.message, { error: true }); return; } // a stale version: show what is there now
      announce(e.message, { error: true }); // network loss: the page and the typed time stay, press again
    } finally { busy = false; for (const b of [ok, other, no, send2]) b.removeAttribute("aria-disabled"); }
  };
  ok.addEventListener("click", () => answer("confirm"));
  no.addEventListener("click", () => answer("decline"));
  other.addEventListener("click", () => { picker.hidden = !picker.hidden; if (!picker.hidden) date.focus(); });
  send2.addEventListener("click", () => {
    const r = toInstant(date.value, time.value);
    if (r.error) { showErrors([date, time], [{ input: !date.value ? date : time, message: r.error }]); return; }
    showErrors([date, time], []);
    answer("other_time", { requested_starts_at: r.iso });
  });
  return card;
}

if (!/^[A-Za-z0-9_-]{43}$/.test(token)) { content.replaceChildren(stateBox("error", BAD_LINK)); } else guard(content, load);
