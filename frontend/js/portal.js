// portal.html#<token>: the customer's page. No login: the link is the key (sent as X-Portal-Token, never in a URL that is requested, never stored).
// It shows everything agreed: the professional, the job, each visit ("מאשר" / "מועד אחר" / "לא מתאים"), the price estimate (items, VAT, total, the overrun)
// with approve / decline / a question, additions waiting for approval, updates inside the overrun ("ראיתי"), and the final bill.
// Every answer is bound to the version and the view_hash that were shown. The internal note and the internal events never come from the server.
import { ApiError, MSG, readJson, send } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading, showErrors, stateBox } from "./dom.js";
import { billList, hasBill } from "./billview.js";
import { bdi, fmtD, fmtDT, grp, guard, money, newWindow, row } from "./ui.js";
import { VISIT_KIND, toInstant, waUrl } from "./visit.js";
import { safeHref } from "./profilefields.js";

const token = decodeURIComponent(location.hash.slice(1));
history.replaceState(null, "", location.pathname + location.search); // the token stays in this variable only, not in the address bar or history
const content = $("#content");
const STATUS = { proposed: "ממתין לתשובה שלכם", confirmed: "אישרתם", declined: "דחיתם", change_requested: "ביקשתם מועד אחר", cancelled: "בוטל" };
const AFTER = { confirmed: "✓ המועד אושר. אין צורך בפעולה נוספת.", declined: "דחיתם את המועד. ממתינים לבעל המקצוע.", change_requested: "ביקשתם מועד אחר. ממתינים לבעל המקצוע." }; // once answered, the visit is information only: the buttons never come back
const KIND = { part: "חלק", labor: "עבודה", other: "אחר" };
const DECIDED = { approved: "אישרתם", rejected: "דחיתם", pending: "ממתין לתשובה שלכם" };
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

let drawn = false; // after an answer the page is drawn again: the focused button is gone, so focus goes to the heading
let cfId = 0;

// A binding answer asks once more, inside the page (not a browser dialog): the question with the amount, "כן" and "חזרה". The first button gets the focus.
function confirmFirst(actions, question, yesText, run) {
  const id = "cf-" + ++cfId;
  const yes = el("button", { type: "button", class: "btn secondary", id: id + "-yes", "aria-describedby": id }, yesText), back = el("button", { type: "button", class: "btn secondary", id: id + "-back" }, "חזרה");
  const box = el("div", { class: "form", role: "group", "aria-label": "אישור התשובה" }, el("p", { class: "tag", id }, question), el("div", { class: "actions" }, yes, back));
  const opener = document.activeElement;
  actions.hidden = true; actions.after(box); yes.focus();
  yes.addEventListener("click", () => { box.remove(); actions.hidden = false; run(); });
  back.addEventListener("click", () => { box.remove(); actions.hidden = false; opener?.focus(); });
}

async function load(message) {
  let v;
  try { v = await call("/portal"); } catch (e) {
    if (e.badLink) { content.replaceChildren(stateBox("error", e.message)); announce(e.message, { error: true }); return; }
    throw e; // a network loss or a server error: guard() shows it with "לנסות שוב"
  }
  const prof = v.professional || {}, biz = prof.business_name || prof.full_name || "בעל המקצוע";
  const visits = v.appointments.filter((a) => a.status !== "cancelled");
  const open = v.agreements.filter((a) => a.awaiting_decision);
  const asked = (what) => ask(prof, v.work_order?.title, what);
  const askVisit = visits.filter((a) => a.status === "proposed" && (a.actions || []).length), askAdd = v.changes.filter((c) => c.awaiting_decision), askPerm = v.permissions.filter((p) => p.awaiting_decision);
  const curVisits = visits.filter((a) => (a.status === "proposed" && (a.actions || []).length) || ((a.status === "change_requested" || a.status === "declined") && Date.parse(a.starts_at) > Date.now())); // the visit that is being settled, answered or not
  const next = visits.filter((a) => a.status === "confirmed" && Date.parse(a.starts_at) > Date.now()).sort((x, y) => Date.parse(x.starts_at) - Date.parse(y.starts_at))[0];
  const revised = open.some((a) => a.revised);
  const started = !!v.work_order?.in_progress; // the professional pressed "התחלת העבודה"
  const needs = open.length + askAdd.length + askPerm.length + askVisit.length > 0;
  const final = !!(v.can_feedback || v.feedback);
  const startedCard = started && !final ? [banner("העבודה החלה", "בעל המקצוע התחיל לעבוד. כאן אפשר לראות את מועד הביקור והעלות.")] : [];
  const showBill = v.bill && (hasBill(v.bill) || v.bill.summary_text || v.bill.visit_fee);
  const site = safeHref(prof.website);
  const first = (v.customer?.full_name || "").trim().split(/\s+/)[0];
  // ONE stage at a time, never the history: the headline, the cards of that stage, nothing older
  let head, cards;
  if (final) { head = "העבודה הסתיימה, תודה שבחרת בנו"; cards = [bill(v.bill, true), closing(biz, prof), feedbackCard(v)]; }
  else if (askAdd.length) { head = "עדכון קטן בעבודה שלך"; cards = [...(showBill ? [bill(v.bill, false)] : []), ...askAdd.map((c) => addition(c, asked)), ...askPerm.map((p) => permission(p)), ...(v.updates.some((u) => !u.seen) ? [updates({ ...v, updates: v.updates.filter((u) => !u.seen) }, biz)] : [])]; }
  else if (open.length) { head = curVisits.length ? `היי ${first || "שלום"}, תודה שפנית אלינו` : revised ? "הצעת מחיר מעודכנת מוכנה" : "הצעת המחיר שלך מוכנה"; cards = [...startedCard, ...(curVisits.length ? curVisits : started && next ? [next] : []).map((a) => visit(a, v)), ...open.map((a) => estimate(a, v, asked)), ...askPerm.map((p) => permission(p))]; }
  else if (curVisits.length || askPerm.length) { head = v.bill?.lines?.length ? "עדכון קטן בעבודה שלך" : `היי ${first || "שלום"}, תודה שפנית אלינו`; cards = [...startedCard, ...curVisits.map((a) => visit(a, v)), ...askPerm.map((p) => permission(p)), ...(showBill ? [bill(v.bill, false)] : [])]; }
  else {
    const unseen = v.updates.filter((u) => !u.seen);
    head = unseen.length ? "עדכון קטן בעבודה שלך" : started ? "העבודה החלה" : next || showBill ? "תודה, הכול מעודכן אצלנו" : `היי ${first || "שלום"}, תודה שפנית אלינו`; // an update waiting for "ראיתי" is not "all up to date"
    cards = [...startedCard, ...(next ? [visit(next, v)] : []), ...(showBill ? [bill(v.bill, false)] : []), ...(unseen.length ? [updates({ ...v, updates: unseen }, biz)] : [])];
  }
  if (!final && v.events.some((e) => e.event_type === "work_progress")) cards.push(progress(v.events)); // notes the professional chose to show
  $("#h1").textContent = head; document.title = `${head} – מה סיכמנו`;
  content.replaceChildren(
    el("div", { class: "card portal-hero", role: "group", "aria-labelledby": "biz-h" }, el("div", { class: "ph-top" }, el("h2", { id: "biz-h" }, biz), needs ? el("span", { class: "pill" }, "ממתין לתשובתך") : null),
      prof.business_name && prof.full_name ? el("p", {}, prof.full_name) : null,
      prof.phone ? el("p", {}, "טלפון: ", el("a", { href: `tel:${prof.phone.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, prof.phone)) : null,
      site ? el("p", {}, "אתר: ", el("a", { href: site, target: "_blank", rel: "noopener noreferrer", dir: "ltr" }, site.replace(/^https?:\/\//, "")), newWindow()) : null, // only an http(s) address becomes a link
      el("p", { class: "mut" }, [v.work_order?.title, v.work_order?.address].filter(Boolean).join(" · "))),
    ...cards,
    ...(cards.length ? [] : [stateBox("empty", "אין כרגע ביקורים או הצעות להצגה.")]),
    ...(v.expires_at ? [el("p", { class: "mut noprint", id: "link-expiry" }, "הקישור בתוקף עד ", bdi(fmtD(v.expires_at)))] : []),
    ...(prof.a11y_contact_name || prof.a11y_contact_phone || prof.a11y_contact_email ? [a11y(prof)] : []));
  const foot = document.querySelector(".site-footer a"); // the statement shows THIS professional's contact: the token goes in the hash, which is never sent anywhere
  if (foot) foot.href = `/pages/accessibility.html#${encodeURIComponent(token)}`;
  if (drawn) focusHeading();
  drawn = true;
  if (message) announce(message);
}

// "יש לי שאלה": the customer asks the professional directly (WhatsApp, or a phone call when there is no usable number); nothing is stored here.
function ask(prof, title, what) {
  const link = waUrl(prof.phone, `שלום, יש לי שאלה על ${what}${title ? ` (${title})` : ""}: `);
  return link ? el("a", { class: "btn secondary", href: link, target: "_blank", rel: "noopener" }, "יש לי שאלה", newWindow())
    : el("p", { class: "mut" }, prof.phone ? "יש לי שאלה: אפשר להתקשר למספר שלמעלה." : "יש לי שאלה: אפשר לפנות לבעל המקצוע.");
}

// One answer call for a decision card (estimate, addition, permission); the buttons stay while it runs, a stale view reloads what is there now.
function decisionButtons(type, it, labels, extraNodes = [], confirmQ = null) {
  const ok = el("button", { type: "button", class: "btn secondary", id: `dec-ok-${it.id}` }, labels[0]), no = el("button", { type: "button", class: "btn secondary", id: `dec-no-${it.id}` }, labels[1]); // approve and decline: the same component (UX.md)
  let busy = false;
  const run = async (decision) => {
    if (busy) return;
    busy = true; clearAnnounce();
    for (const b of [ok, no]) b.setAttribute("aria-disabled", "true");
    try { await call("/portal/decisions", "POST", { type, id: it.id, version: it.version, decision, view_hash: it.view_hash }); await load("✓ התשובה נשלחה. תודה!"); }
    catch (e) {
      if (e.badLink) { content.replaceChildren(stateBox("error", e.message)); announce(e.message, { error: true }); return; }
      if (e.refetch || e.status === 409) { await load(); announce("התוכן עודכן בינתיים. הצגנו את המצב העדכני, בדקו ואשרו שוב.", { error: true }); return; }
      announce(e.message, { error: true });
    } finally { busy = false; for (const b of [ok, no]) b.removeAttribute("aria-disabled"); }
  };
  const choice = el("div", { class: "actions" }, ok, no);
  ok.addEventListener("click", () => (confirmQ ? confirmFirst(choice, confirmQ, "כן, לאשר", () => run("approved")) : run("approved"))); no.addEventListener("click", () => run("rejected"));
  return el("div", { class: "form" }, choice, ...(extraNodes.length ? [el("div", { class: "actions" }, ...extraNodes)] : [])); // the question to the professional has its own row
}

function lines(it) {
  const rows = (it.items || []).map((i) => row(`${KIND[i.kind] || i.kind}: ${i.description}`, i.amount === null ? "עוד לא ידוע" : money(i.amount)));
  if (it.add_vat) rows.push(row(`מע"מ ${it.vat_rate}%`, money(it.vat_amount)));
  return rows;
}

function estimate(a, v, asked) {
  const card = el("div", { class: "card portal-estimate", role: "group", "aria-labelledby": `e-${a.id}` }, el("h2", { id: `e-${a.id}` }, a.revised ? "הצעת מחיר מעודכנת" : "הצעת מחיר"),
    el("ul", { class: "receipt" }, ...(a.items ? lines(a) : [row("תיאור", a.terms)]), row(a.is_estimate ? "סך הכול (הערכה)" : "סך הכול", money(a.total_amount), "total")),
    a.has_unknown ? el("p", { class: "mut" }, "חלק מהסכומים עוד לא ידועים, והם לא נכללים בסכום.") : null,
    a.overrun_cap ? el("p", { class: "tag", id: `cap-${a.id}` }, `ייתכן שינוי עד ₪${grp(a.overrun_cap)} בלי אישור נוסף`) : null,
    a.awaiting_decision ? null : el("p", { class: "tag" }, DECIDED[a.status] || a.status));
  if (a.awaiting_decision) card.append(decisionButtons("agreement", a, ["מאשר/ת את ההצעה", "לא מאשר/ת"], [asked("הצעת המחיר")], `לאשר הצעה על ₪${grp(a.total_amount)}?`));
  return card;
}

function addition(c, asked) {
  return el("div", { class: "card portal-change", role: "group", "aria-labelledby": `c-${c.id}` }, el("h2", { id: `c-${c.id}` }, "תוספת שממתינה לאישור"),
    el("p", {}, c.description), el("p", {}, "סכום התוספת כולל מע\"מ: ", money(c.additional_amount), ". הפירוט מופיע בחשבון למעלה, מסומן \"ממתין לאישור\"."),
    c.additional_time ? el("p", { class: "mut" }, "זמן נוסף: " + c.additional_time) : null,
    decisionButtons("change_request", c, ["מאשר/ת את התוספת", "לא מאשר/ת"], [asked("התוספת")], `לאשר תוספת של ₪${grp(c.additional_amount)}?`));
}

function permission(p) {
  return el("div", { class: "card portal-permission", role: "group", "aria-labelledby": `p-${p.id}` }, el("h2", { id: `p-${p.id}` }, "אישור מראש לעבודה נוספת"),
    el("p", {}, p.permitted_scope), el("ul", { class: "receipt" }, row("עד סכום של", money(p.maximum_amount), "total")), p.conditions ? el("p", { class: "mut" }, p.conditions) : null,
    decisionButtons("permission", p, ["מאשר/ת", "לא מאשר/ת"], [], `לאשר עבודה נוספת עד ₪${grp(p.maximum_amount)}?`));
}

// updates inside the agreed overrun: informational ("ראיתי"), never an approval; the question goes to the professional
function updates(v, biz) {
  const o = v.overrun, total = v.bill?.grand_total || v.agreed_total;
  const wrap = el("div", { class: "updates-wrap" });
  for (const u of v.updates) {
    const seen = el("button", { type: "button", class: "btn primary", id: `seen-${u.id}` }, "ראיתי");
    const qin = el("textarea", { id: `q-${u.id}`, name: "q", rows: 2, maxlength: 1000 }), qsend = el("button", { type: "button", class: "btn primary" }, "שליחת השאלה");
    const qform = el("div", { class: "form", hidden: true }, el("div", { class: "field" }, el("label", { for: qin.id }, "מה השאלה?"), qin, el("span", { class: "error", id: qin.id + "-err" })), qsend);
    const qopen = el("button", { type: "button", class: "btn secondary", id: `qopen-${u.id}`, "aria-expanded": "false", "aria-controls": `qf-${u.id}` }, "יש לי שאלה");
    qform.id = `qf-${u.id}`;
    const act = async (path, body, msg) => {
      clearAnnounce();
      try { await call(path, "POST", body); await load(msg); } catch (e) { if (e.badLink) { content.replaceChildren(stateBox("error", e.message)); return; } if (e.status === 409) { await load(); announce(e.message, { error: true }); return; } announce(e.message, { error: true }); }
    };
    seen.addEventListener("click", () => act(`/portal/updates/${u.id}/seen`, undefined, "✓ סומן שראיתם"));
    qopen.addEventListener("click", () => { qform.hidden = !qform.hidden; qopen.setAttribute("aria-expanded", String(!qform.hidden)); if (!qform.hidden) qin.focus(); });
    qsend.addEventListener("click", () => { if (!qin.value.trim()) { showErrors([qin], [{ input: qin, message: "יש לכתוב את השאלה" }]); return; } act(`/portal/updates/${u.id}/question`, { question: qin.value.trim() }, "✓ השאלה נשלחה"); });
    wrap.append(el("div", { class: "card portal-updates", role: "group", "aria-labelledby": `up-h-${u.id}` }, el("h2", { id: `up-h-${u.id}` }, `עדכון מ${biz}`), el("p", { class: "mut" }, "לא צריך לאשר"),
      el("ul", { class: "receipt" }, el("li", { class: "rrow addition" }, el("span", {}, u.description, el("small", { class: "sub-label" }, bdi(fmtDT(u.created_at)))), el("span", {}, "+", money(u.amount))), total ? row("סה״כ", money(total), "total") : null),
      o ? el("p", { class: "mut" }, `החריגה המוסכמת: עד ₪${grp(o.maximum)}. נוצלו ₪${grp(o.used)}, נשארו ₪${grp(o.remaining)}.`) : null,
      u.question ? el("p", { class: "mut" }, "השאלה שלכם: " + u.question) : null,
      u.seen ? el("p", { class: "tag" }, "✓ ראיתם") : el("div", { class: "actions" }, seen, u.question ? null : qopen), u.seen || u.question ? null : qform));
  }
  return wrap;
}

// notes the professional chose to show (internal ones never come from the server)
function progress(events) {
  return el("div", { class: "card portal-progress", role: "group", "aria-labelledby": "pg-h" }, el("h2", { id: "pg-h" }, "עדכונים מהעבודה"),
    el("ul", { class: "list" }, ...events.filter((e) => e.event_type === "work_progress").map((e) => el("li", {}, el("span", { class: "sub" }, bdi(fmtDT(e.created_at))), el("p", {}, e.description)))));
}

// the professional's accessibility contact (the statement itself is linked in the footer)
function a11y(prof) {
  const { a11y_contact_name: n, a11y_contact_phone: p, a11y_contact_email: m } = prof;
  return el("div", { class: "card portal-a11y noprint", role: "group", "aria-labelledby": "a11y-h" }, el("h2", { id: "a11y-h" }, "נגישות"),
    el("p", {}, "איש קשר לנגישות: ", n || "", p ? [" · ", el("a", { href: `tel:${p.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, p)] : "", m ? [" · ", el("a", { href: `mailto:${m}`, dir: "ltr" }, m)] : ""));
}

// after the job: one optional free-text answer, sent once per job (the server refuses a second one); it is shown to the professional on the card and in the job file
function feedbackCard(v) {
  if (v.feedback) return el("div", { class: "card portal-feedback noprint", role: "group", "aria-labelledby": "fb-h" }, el("h2", { id: "fb-h" }, "איך היה השירות?"), el("p", { class: "tag" }, "✓ תודה! המשוב שלכם נשלח"), el("p", { class: "said" }, v.feedback.text));
  const box = el("textarea", { id: "fb-text", name: "fb", rows: 4, maxlength: 1000, "aria-describedby": "fb-count fb-text-err" });
  const count = el("p", { class: "counter", id: "fb-count" }, "עד 1000 תווים. אפשר לדלג."), send = el("button", { type: "button", class: "btn primary block", id: "fb-send" }, "שליחת המשוב");
  const card = el("div", { class: "card portal-feedback noprint", role: "group", "aria-labelledby": "fb-h" }, el("h2", { id: "fb-h" }, "איך היה השירות?"),
    el("div", { class: "field" }, el("label", { for: box.id }, "אפשר לכתוב כמה מילים לבעל המקצוע (לא חובה)"), box, el("span", { class: "error", id: "fb-text-err" })), count, send);
  let busy = false;
  box.addEventListener("input", () => { count.textContent = `${box.value.length} מתוך 1000 תווים`; });
  send.addEventListener("click", async () => {
    if (busy) return;
    const text = box.value.trim();
    if (!text) { showErrors([box], [{ input: box, message: "יש לכתוב משהו לפני השליחה" }]); return; }
    busy = true; clearAnnounce(); send.setAttribute("aria-disabled", "true");
    try { await call("/portal/feedback", "POST", { text }); await load("✓ תודה! המשוב נשלח"); }
    catch (e) {
      if (e.badLink) { content.replaceChildren(stateBox("error", e.message)); announce(e.message, { error: true }); return; }
      if (e.code === "already_sent") { await load(); announce("כבר שלחתם משוב על העבודה הזו.", { error: true }); return; }
      announce(e.status === 409 ? "אפשר לכתוב משוב רק אחרי שהעבודה הסתיימה." : e.status === 422 ? "המשוב ארוך מדי או לא תקין. קצרו ונסו שוב." : e.message, { error: true });
    } finally { busy = false; send.removeAttribute("aria-disabled"); }
  });
  return card;
}

// a headline card of the stage ("העבודה החלה")
const banner = (title, text) => el("div", { class: "card portal-started", role: "group", "aria-labelledby": "started-h" }, el("h2", { id: "started-h" }, title), el("p", {}, text));

// ONE bill: base rows, "תוספת" with its rows, VAT, one total; the diagnosis visit in its own table; the professional's words under their own heading
function bill(b, final) {
  const save = el("button", { type: "button", class: "btn secondary block noprint", id: "save-pdf", "aria-describedby": "save-pdf-hint" }, "שמירה כ-PDF");
  save.addEventListener("click", () => window.print()); // the print sheet has "Save as PDF"; only the summary and the bill print (the other cards are noprint)
  return el("div", { class: "card portal-bill", role: "group", "aria-labelledby": "bill-h" }, el("h2", { id: "bill-h" }, final ? "החשבון הסופי" : "החשבון המעודכן"), billList(b, { customer: true, summary: true }),
    ...(final ? [save, el("p", { class: "mut noprint", id: "save-pdf-hint" }, "נפתח חלון ההדפסה. בוחרים שם \"שמירה כ-PDF\" ושומרים את הקובץ.")] : []));
}

// the end: one filled "תודה" (the warm line is the headline)
function closing(biz, prof) {
  const name = (prof.full_name || biz).trim();
  const thanks = el("button", { type: "button", class: "btn primary block", id: "thanks" }, "תודה");
  thanks.addEventListener("click", () => { thanks.hidden = true; announce(`תודה רבה! ${name} ישמח לעמוד לרשותך שוב`); });
  return el("div", { class: "card portal-closing noprint", role: "group", "aria-label": "תודה" }, thanks);
}

function visit(a, v) {
  const where = a.location || v.work_order?.address || "";
  const card = el("div", { class: "card portal-visit", role: "group", "aria-labelledby": `v-${a.id}` },
    el("h2", { id: `v-${a.id}` }, VISIT_KIND[a.kind] || "ביקור"),
    el("ul", { class: "receipt" }, el("li", { class: "rrow" }, el("span", {}, "מועד"), bdi(fmtDT(a.starts_at))), where ? el("li", { class: "rrow" }, el("span", {}, "כתובת"), el("span", {}, where)) : null,
      a.kind === "diagnosis" ? el("li", { class: "rrow", id: `fee-${a.id}` }, el("span", {}, "עלות הביקור"), a.fee ? el("span", {}, money(a.fee.total), a.fee.vat_rate ? ` כולל מע"מ ${a.fee.vat_rate}%` : "", ", בנפרד ממחיר העבודה") : el("span", {}, "בלי תשלום")) : null, // the price is said BEFORE the customer answers
      el("li", { class: "rrow" }, el("span", {}, "מצב"), el("span", {}, STATUS[a.status] || a.status))),
    a.requested_starts_at ? el("p", {}, "ביקשתם: ", bdi(fmtDT(a.requested_starts_at))) : null);
  const can = new Set(a.actions || []);
  if (!can.size) { if (AFTER[a.status]) card.append(el("p", { class: "tag", id: `after-${a.id}` }, AFTER[a.status])); return card; }
  const ok = el("button", { type: "button", class: "btn secondary", id: `ok-${a.id}` }, "מאשר"), other = el("button", { type: "button", class: "btn secondary", id: `other-${a.id}` }, "מועד אחר"), no = el("button", { type: "button", class: "btn secondary", id: `no-${a.id}` }, "לא מתאים");
  const date = el("input", { id: `d-${a.id}`, name: "d", type: "date" }), time = el("input", { id: `t-${a.id}`, name: "t", type: "time" });
  const field = (i, t) => el("div", { class: "field" }, el("label", { for: i.id }, t), i, el("span", { class: "error", id: i.id + "-err" }));
  const send2 = el("button", { type: "button", class: "btn primary block" }, "שליחת המועד");
  const picker = el("div", { class: "form", hidden: true, id: `pk-${a.id}` }, field(date, "מועד מתאים: תאריך"), field(time, "שעה"), send2);
  other.setAttribute("aria-expanded", "false"); other.setAttribute("aria-controls", picker.id);
  // optional, asked only when there is no address yet: the server fills an empty field and never replaces one
  const mail = window.MS_CONFIG.customerEmail && can.has("confirm") && !v.has_email ? el("input", { id: `m-${a.id}`, name: "email", type: "email", dir: "ltr", maxlength: 254, autocomplete: "email", "aria-describedby": `m-${a.id}-hint m-${a.id}-err` }) : null;
  if (mail) card.append(el("div", { class: "field" }, el("label", { for: mail.id }, "אימייל (לא חובה)"),
    el("span", { class: "hint", id: `m-${a.id}-hint` }, "אם תאשרו עם אימייל, הוא יישמר אצל בעל המקצוע וישמש לשליחת הפגישה ליומן, עדכונים ותזכורות. ", el("a", { href: "/pages/privacy.html", target: "_blank", rel: "noopener" }, "מדיניות הפרטיות", newWindow())),
    mail, el("span", { class: "error", id: `m-${a.id}-err` })));
  card.append(el("div", { class: "actions" }, ...[can.has("confirm") && ok, can.has("other_time") && other, can.has("decline") && no].filter(Boolean)), picker);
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
  ok.addEventListener("click", () => {
    const email = mail?.value.trim();
    if (email && !/^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/.test(email)) { showErrors([mail], [{ input: mail, message: "כתובת האימייל אינה תקינה. אפשר גם להשאיר ריק." }]); return; }
    if (mail) showErrors([mail], []);
    answer("confirm", email ? { email } : {});
  });
  const actionsRow = card.querySelector(".actions"); // declining a visit is binding: it asks once more
  no.addEventListener("click", () => confirmFirst(actionsRow, `לדחות את ${VISIT_KIND[a.kind] || "הביקור"} ב-${fmtDT(a.starts_at)}?`, "כן, לדחות", () => answer("decline")));
  other.addEventListener("click", () => { picker.hidden = !picker.hidden; other.setAttribute("aria-expanded", String(!picker.hidden)); if (!picker.hidden) date.focus(); });
  send2.addEventListener("click", () => {
    const r = toInstant(date.value, time.value);
    if (r.error) { showErrors([date, time], [{ input: !date.value ? date : time, message: r.error }]); return; }
    showErrors([date, time], []);
    answer("other_time", { requested_starts_at: r.iso });
  });
  return card;
}

if (!/^[A-Za-z0-9_-]{43}$/.test(token)) { content.replaceChildren(stateBox("error", BAD_LINK)); } else guard(content, load);
