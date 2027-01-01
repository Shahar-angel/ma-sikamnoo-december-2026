// portal.html#<token>: the customer's page. No login: the link is the key (sent as X-Portal-Token, never in a URL that is requested, never stored).
// portal.html?app=<id>: the same page for a job saved in the app; the address holds only the entry's id, the token stays in the phone's storage.
// Everything that waits for an answer is ONE request at the top, with one approve and one decline (the server records all of it or nothing).
// Its words and their order come from messages.js, the same source as the WhatsApp message. Updates inside the overrun ("ראיתי") and the final bill follow.
// The answer is bound to the hash of the exact parts that were shown. The internal note and the internal events never come from the server.
import { ApiError, MSG, readJson, send } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading, openSheet, showErrors, stateBox } from "./dom.js";
import { billList, hasBill } from "./billview.js";
import { bdi, fmtD, fmtDT, grp, guard, liveRefresh, money, newWindow, redraw, row } from "./ui.js";
import { det } from "./disc.js";
import { approval, requestNote, requestParts, sh } from "./messages.js";
import { safeHref } from "./profilefields.js";
import { forget, jobs, portalCall, removeJob, role, saveJob, setRole } from "./device.js";
import { cover, pushBlock } from "./custpush.js";
import { ios, standalone } from "./notify.js";

const appId = new URLSearchParams(location.search).get("app");
const token = appId ? jobs().find((j) => j.id === appId)?.token || "" : decodeURIComponent(location.hash.slice(1));
history.replaceState(null, "", location.pathname + location.search); // the token stays in this variable only, not in the address bar or history
const content = $("#content");
const STATUS = { confirmed: "אישרתם", declined: "לא אישרתם", change_requested: "ביקשתם מועד אחר" };
const AFTER = { confirmed: "✓ המועד אושר. אין צורך בפעולה נוספת.", declined: "לא אישרתם את המועד. בעל המקצוע יציע מועד אחר.", change_requested: "ביקשתם מועד אחר. ממתינים לבעל המקצוע." }; // once answered, the visit is information only: the buttons never come back
const DECIDED = { approved: "✓ אישרתם", rejected: "לא אישרתם" };
const BAD_LINK = "הקישור פג תוקף או אינו תקין. בקשו מבעל המקצוע קישור חדש.";

async function call(path, method = "GET", body) {
  const res = await send(window.MS_CONFIG.apiBase + path, { method, body, headers: { "X-Portal-Token": token } });
  const data = await readJson(res);
  if (res.ok) return data;
  const e = data && data.error;
  if (res.status === 404 || res.status === 401) throw new ApiError(res.status, "bad_link", BAD_LINK, { badLink: true, gone: res.status === 404 && e?.code === "not_found" });
  if (res.status === 409) throw new ApiError(409, (e && e.code) || "conflict", "הביקור עודכן בינתיים. הצגנו את המצב העדכני.", { refetch: true });
  throw new ApiError(res.status, (e && e.code) || "http_error", (e && typeof e.message === "string" && e.message) || MSG.generic);
}

// the link or the saved job opens nothing any more. A saved job is dropped quietly and the list says so in one line.
function dead(e) {
  if (appId && e.gone) {
    forget(appId);
    try { sessionStorage.setItem("ms.cust.gone", "1"); } catch { /* the list still opens */ }
    location.replace("/pages/my.html?list=1");
    return;
  }
  content.replaceChildren(stateBox("error", e.message)); announce(e.message, { error: true });
}

// opened from WhatsApp: one quiet line to keep the job in the app. On an iPhone the installed app cannot see Safari's storage, so the link is copied instead.
let kept = false;
function keepLine() {
  const line = el("p", { class: "mut noprint keep-line" });
  const done = () => line.replaceChildren("✓ נשמר באפליקציה. ", el("a", { class: "link", href: "/pages/my.html?list=1" }, "לעבודות שלי"));
  if (kept) { done(); return line; }
  const copy = ios && !standalone;
  const press = el("button", { type: "button", class: "link", id: "keep" }, copy ? "העתקת הקישור" : "לשמור באפליקציה");
  let busy = false;
  press.addEventListener("click", async () => {
    if (busy) return;
    busy = true; clearAnnounce();
    try {
      if (copy) {
        await navigator.clipboard.writeText(`${location.origin}${location.pathname}#${token}`).catch(() => { throw new Error("לא הצלחנו להעתיק. אפשר להעתיק את ההודעה מהוואטסאפ."); });
        announce("✓ הקישור הועתק. פתחו את האפליקציה והדביקו אותו שם.");
      } else {
        const made = await saveJob(token);
        if (!role()) setRole("customer"); // never changes a stored choice
        await cover(jobs().find((j) => j.id === made.id).token);
        kept = true; done(); announce("✓ העבודה נשמרה באפליקציה"); line.querySelector("a").focus();
      }
    } catch (e) { if (e.gone) dead({ message: BAD_LINK }); else announce(e.message, { error: true }); }
    finally { busy = false; }
  });
  line.append(press, copy ? " ואז פותחים את אפליקציית מה סיכמנו ומדביקים אותו שם." : "");
  return line;
}

let drawn = false; // after an answer the page is drawn again: the focused button is gone, so focus goes to the heading
let shown = ""; // what is on the screen, so a page that is open is drawn again only when something changed
let asked = null; // the hash of the request on the screen whose buttons wait for a press

// silent: the page keeping itself current (ui.js liveRefresh)
async function load(message, silent = false) {
  let v;
  try { v = await call("/portal"); } catch (e) {
    if (e.badLink) { dead(e); return; }
    throw e; // a network loss or a server error: guard() shows it with "לנסות שוב"
  }
  const sig = JSON.stringify({ ...v, expires_at: 0 }); // the end of a saved job moves by itself
  if (silent && sig === shown) return;
  if (silent && asked && v.request && v.request.hash !== asked) { hold(); return; } // never another sum or date under a finger that is on the way
  const draw = () => {
  const prof = v.professional || {}, biz = prof.business_name || prof.full_name || "בעל המקצוע";
  const visits = v.appointments.filter((a) => a.status !== "cancelled");
  const req = v.request;
  asked = req && !req.expired ? req.hash : null;
  const asks = (type) => !!req && req.parts.some((p) => p.type === type);
  const settled = visits.filter((a) => (a.status === "change_requested" || a.status === "declined") && Date.parse(a.starts_at) > Date.now() && !asks("appointment")).map((a) => visit(a, v)); // answered, still ahead
  const next = visits.filter((a) => a.status === "confirmed" && Date.parse(a.starts_at) > Date.now()).sort((x, y) => Date.parse(x.starts_at) - Date.parse(y.starts_at))[0];
  const started = !!v.work_order?.in_progress; // the professional pressed "התחלת העבודה"
  const final = !!(v.can_feedback || v.feedback);
  const startedCard = started && !final ? [banner("העבודה החלה", "בעל המקצוע התחיל לעבוד. כאן אפשר לראות את מועד הביקור והעלות.")] : [];
  const showBill = v.bill && (hasBill(v.bill) || v.bill.summary_text || v.bill.visit_fee);
  const site = safeHref(prof.website);
  const first = (v.customer?.full_name || "").trim().split(/\s+/)[0];
  // ONE stage at a time, never the history: the headline, what waits for an answer, then the cards of that stage
  const unseen = v.updates.filter((u) => !u.seen);
  const theBill = showBill ? [bill(v.bill, false)] : [], theUpdates = unseen.length ? [updates({ ...v, updates: unseen }, biz)] : [];
  const greet = `היי ${first || "שלום"}, תודה שפנית אלינו`;
  let head, cards;
  if (final) { head = "העבודה הסתיימה, תודה שבחרת בנו"; cards = [bill(v.bill, true), closing(biz, prof), feedbackCard(v)]; }
  else if (req) {
    head = asks("appointment") ? greet : asks("agreement") ? (v.agreements.some((a) => a.awaiting_decision && a.revised) ? "הצעת מחיר מעודכנת מוכנה" : "הצעת המחיר שלך מוכנה") : "עדכון קטן בעבודה שלך";
    cards = [request(v), ...startedCard, ...(next ? [visit(next, v)] : []), ...theBill, ...theUpdates];
  } else {
    head = unseen.length || settled.length ? "עדכון קטן בעבודה שלך" : started ? "העבודה החלה" : next || showBill ? "תודה, הכול מעודכן אצלנו" : greet; // an update waiting for "ראיתי" is not "all up to date"
    cards = [...answered(v), ...startedCard, ...(next ? [visit(next, v)] : []), ...settled, ...theBill, ...theUpdates];
  }
  if (!final && v.events.some((e) => e.event_type === "work_progress")) cards.push(progress(v.events));// notes the professional chose to show
  $("#h1").textContent = head; document.title = `${head} – מה סיכמנו`;
  content.replaceChildren(
    ...(appId ? [el("p", { class: "noprint" }, el("a", { class: "link", id: "back", href: "/pages/my.html?list=1" }, "→ לעבודות שלי"))] : []),
    el("div", { class: "card portal-hero", role: "group", "aria-labelledby": "biz-h" }, el("div", { class: "ph-top" }, el("h2", { id: "biz-h" }, biz), req && !req.expired ? el("span", { class: "pill" }, "ממתין לתשובתך") : null),
      prof.business_name && prof.full_name ? el("p", {}, prof.full_name) : null,
      prof.phone ? el("p", {}, "טלפון: ", el("a", { href: `tel:${prof.phone.replace(/[^0-9+]/g, "")}`, dir: "ltr" }, prof.phone)) : null,
      site ? el("p", {}, "אתר: ", el("a", { href: site, target: "_blank", rel: "noopener noreferrer", dir: "ltr" }, site.replace(/^https?:\/\//, "")), newWindow()) : null, // only an http(s) address becomes a link
      el("p", { class: "mut" }, [v.work_order?.title, v.work_order?.address].filter(Boolean).join(" · "))),
    ...cards,
    ...(cards.length ? [] : [stateBox("empty", "כאן יופיע מה שבעל המקצוע ישלח לכם. אין כרגע מה לאשר.")]),
    ...(appId ? (req && !req.expired ? [] : [pushBlock()]) : [keepLine()]), // nothing competes with an answer that waits
    ...(appId ? [removeLine(biz, v.work_order?.title)] : []),
    ...(v.expires_at && !appId ? [el("p", { class: "mut noprint", id: "link-expiry" }, "הקישור בתוקף עד ", bdi(fmtD(v.expires_at)))] : []),
    ...(prof.a11y_contact_name || prof.a11y_contact_phone || prof.a11y_contact_email ? [a11y(prof)] : []));
  const foot = document.querySelector(".site-footer a"); // the statement shows THIS professional's contact: the token goes in the hash, which is never sent anywhere
  if (foot && !appId) foot.href = `/pages/accessibility.html#${encodeURIComponent(token)}`; // a saved job's token never goes into an address
  };
  if (silent) { if (!redraw(draw)) return false; } else { draw(); if (drawn) focusHeading(); }
  drawn = true;
  shown = sig;
  if (message) announce(message);
}

// what waits was changed while the page was open: the old content stays, unanswerable, until the person asks to see the new one
function hold() {
  const card = content.querySelector(".portal-ask");
  if (!card || card.querySelector("#ask-changed")) return;
  for (const b of card.querySelectorAll("#ans-ok, #ans-no")) b.setAttribute("aria-disabled", "true");
  const show = el("button", { type: "button", class: "btn primary block", id: "ask-show" }, "הצגת העדכון");
  show.addEventListener("click", () => guard(content, async () => { await load(); focusHeading(); }));
  card.querySelector(".answer").before(el("p", { class: "note", id: "ask-changed" }, "מה שמחכה לאישור שלכם עודכן."), show);
  announce("מה שמחכה לאישור שלכם עודכן. לחצו על הצגת העדכון.");
}

const btn = (id, cls, text) => el("button", { type: "button", class: `btn ${cls} block`, id }, text); // approve filled, decline outlined, the same size (UX.md)
const rows = (list, cls) => list.map(([label, value]) => row(label, value, cls));
const receipt = (...kids) => el("ul", { class: "receipt" }, ...kids.flat());

// a saved job leaves the phone from inside its page: small, and asked first
function removeLine(biz, title) {
  const open = el("button", { type: "button", class: "link", id: "rm" }, "הסרה מהטלפון");
  open.addEventListener("click", () => {
    const yes = el("button", { type: "button", class: "btn primary block", id: "rm-yes" }, "כן, להסיר");
    const no = el("button", { type: "button", class: "btn secondary block", id: "rm-no" }, "לא, להשאיר");
    const dlg = openSheet("להסיר מהטלפון?", el("div", { class: "form" }, el("p", {}, [biz, title].filter(Boolean).join(" · ")),
      el("p", { class: "mut" }, "העבודה עצמה לא משתנה. כדי להחזיר אותה מדביקים שוב את הקישור מהוואטסאפ."), yes, no), open);
    no.addEventListener("click", () => dlg.close());
    yes.addEventListener("click", async () => {
      yes.setAttribute("aria-disabled", "true");
      try { await portalCall(token, "/portal/app/remove", "POST"); }
      catch (e) { if (!e.gone) { yes.removeAttribute("aria-disabled"); announce(e.message, { error: true }); return; } } // not removed on the server: kept here, press again
      removeJob(appId);
      try { sessionStorage.setItem("ms.cust.removed", "1"); } catch { /* no line */ }
      location.assign("/pages/my.html?list=1");
    });
  });
  return el("p", { class: "links noprint" }, open);
}

// one part of the request, in the words and the order of the WhatsApp message
const part = ({ type, id, p }) => el("div", { class: "part", id: `part-${type}-${id}` }, el("h3", {}, p.title), ...p.lead.map((t) => el("p", {}, t)),
  receipt(p.items.length ? rows(p.items) : [], rows(p.sums), p.total ? rows([p.total], "total") : [], rows(p.after)),
  ...p.notes.map((t) => el("p", { class: "mut" }, t)));

// what the button approves, in words and one sum: the visit, the estimate, the additions
function approveLabel(parts, v) {
  const of = (type) => parts.filter((x) => x.type === type).map((x) => v[{ appointment: "appointments", agreement: "agreements", change_request: "changes", permission: "permissions" }[type]].find((r) => r.id === x.id));
  const visits = of("appointment"), ags = of("agreement"), adds = of("change_request"), perms = of("permission");
  const names = [visits.length && (visits.length > 1 ? "את המועדים" : "את המועד"), ags.length && "את ההצעה", adds.length && (adds.length > 1 ? "את התוספות" : "את התוספת"), perms.length && "את העבודה הנוספת"].filter(Boolean);
  const sum = [...ags.map((a) => a.total_amount), ...adds.map((c) => c.additional_amount)].reduce((t, x) => t + Math.round(Number(x) * 100), 0);
  const money = ags.length + adds.length ? `, ${sh((sum / 100).toFixed(2))}` : perms.length ? `, עד ${sh(perms[0].maximum_amount)}` : "";
  return `מאשר/ת ${names.join(" ו")}${money}`;
}

// the ONE request: everything that waits, then one pair of buttons. One press answers; the buttons stay while it runs, a stale view reloads what is there now.
function request(v) {
  const req = v.request;
  const card = el("div", { class: "card portal-ask", role: "group", "aria-labelledby": "ask-h" }, el("h2", { id: "ask-h" }, req.expired ? "מחכים למועד חדש" : "מחכה לאישור שלכם"),
    ...requestParts(req, v).map(part), req.estimate_after_diagnosis ? el("p", { class: "note" }, requestNote) : null);
  if (req.expired) { card.append(el("p", { class: "tag", id: "ask-expired" }, "המועד כבר עבר. בעל המקצוע ישלח מועד חדש, ואז אפשר יהיה לאשר.")); return card; }
  const ok = btn("ans-ok", "primary", approveLabel(req.parts, v)), no = btn("ans-no", "secondary", "לא מאשר/ת");
  ok.dataset.v = no.dataset.v = req.hash; // a changed request never keeps the focus on its buttons
  let busy = false;
  const run = async (decision) => {
    if (busy || ok.getAttribute("aria-disabled") === "true") return;
    busy = true; clearAnnounce();
    for (const b of [ok, no]) b.setAttribute("aria-disabled", "true");
    try { await call("/portal/answer", "POST", { decision, hash: req.hash }); await load("✓ התשובה נשלחה. תודה!"); }
    catch (e) {
      if (e.badLink) { dead(e); return; }
      if (e.refetch || e.status === 409) { await load(); announce("התוכן עודכן בינתיים. הצגנו את המצב העדכני, בדקו ואשרו שוב.", { error: true }); return; }
      announce(e.message, { error: true }); // network loss: the page stays, press again
    } finally { busy = false; for (const b of [ok, no]) b.removeAttribute("aria-disabled"); }
  };
  ok.addEventListener("click", () => run("approved")); no.addEventListener("click", () => run("rejected"));
  card.append(el("div", { class: "answer" }, ok, no));
  return card;
}

// nothing waits: what was answered, in words, and nothing to press again
function answered(v) {
  const estimateAnswered = v.agreements.filter((a) => DECIDED[a.status]).slice(-1);
  const list = [...estimateAnswered.map((a) => [a.status, `את הצעת המחיר, ${sh(a.total_amount)}`]),
    ...v.changes.filter((c) => DECIDED[c.status]).map((c) => [c.status, `את התוספת "${c.description}", ${sh(c.additional_amount)}`]),
    ...v.permissions.filter((p) => DECIDED[p.status]).map((p) => [p.status, `עבודה נוספת עד ${sh(p.maximum_amount)}`])];
  return list.length ? [el("div", { class: "card portal-answered noprint", role: "group", "aria-labelledby": "answered-h" }, el("h2", { id: "answered-h" }, "התשובה שלכם נקלטה"), ...list.map(([s, t]) => el("p", {}, `${DECIDED[s]} ${t}`)))] : [];
}

// updates inside the agreed overrun: informational ("ראיתי"), never an approval
function updates(v, biz) {
  const o = v.overrun, total = v.bill?.grand_total || v.agreed_total;
  const wrap = el("div", { class: "updates-wrap" });
  for (const u of v.updates) {
    const seen = el("button", { type: "button", class: "btn primary block", id: `seen-${u.id}` }, "ראיתי");
    seen.addEventListener("click", async () => {
      clearAnnounce();
      try { await call(`/portal/updates/${u.id}/seen`, "POST"); await load("✓ סומן שראיתם"); } catch (e) { if (e.badLink) { dead(e); return; } if (e.status === 409) { await load(); } announce(e.message, { error: true }); }
    });
    wrap.append(el("div", { class: "card portal-updates", role: "group", "aria-labelledby": `up-h-${u.id}` }, el("h2", { id: `up-h-${u.id}` }, `עדכון מ${biz}`), el("p", { class: "mut" }, "לא צריך לאשר"),
      el("ul", { class: "receipt" }, el("li", { class: "rrow addition" }, el("span", {}, u.description, el("small", { class: "sub-label" }, bdi(fmtDT(u.created_at)))), el("span", {}, "+", money(u.amount))), total ? row("סה״כ", money(total), "total") : null),
      o ? el("p", { class: "mut" }, `החריגה המוסכמת: עד ₪${grp(o.maximum)}. נוצלו ₪${grp(o.used)}, נשארו ₪${grp(o.remaining)}.`) : null,
      u.question ? el("p", { class: "mut" }, "השאלה שלכם: " + u.question) : null,
      u.seen ? el("p", { class: "tag" }, "✓ ראיתם") : seen));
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
      if (e.badLink) { dead(e); return; }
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

// a visit that is not waiting: information only
function visit(a, v) {
  const p = approval("appointment", a, { address: v.work_order?.address });
  const card = el("div", { class: "card portal-visit", role: "group", "aria-labelledby": `v-${a.id}` },
    el("h2", { id: `v-${a.id}` }, p.title), receipt(rows(p.sums), STATUS[a.status] ? [row("מצב", STATUS[a.status])] : []),
    a.requested_starts_at ? el("p", {}, "ביקשתם: ", bdi(fmtDT(a.requested_starts_at))) : null);
  if (AFTER[a.status]) card.append(el("p", { class: "tag", id: `after-${a.id}` }, AFTER[a.status]));
  if (a.status === "confirmed" && window.MS_CONFIG.customerEmail && !v.has_email && Date.parse(a.starts_at) > Date.now()) card.append(emailBox(a));
  return card;
}

// optional, only after the visit was approved and only when there is no address yet: the server fills an empty field and never replaces one
function emailBox(a) {
  const mail = el("input", { id: `m-${a.id}`, name: "email", type: "email", dir: "ltr", maxlength: 254, autocomplete: "email", "aria-describedby": `m-${a.id}-hint m-${a.id}-err` });
  const save = el("button", { type: "button", class: "btn secondary block", id: `m-save-${a.id}` }, "שמירת האימייל");
  save.addEventListener("click", async () => {
    const email = mail.value.trim();
    if (!/^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/.test(email)) { showErrors([mail], [{ input: mail, message: "כתובת האימייל אינה תקינה. אפשר גם לדלג." }]); return; }
    showErrors([mail], []); clearAnnounce(); save.setAttribute("aria-disabled", "true");
    try { await call("/portal/email", "POST", { email }); await load("✓ האימייל נשמר"); }
    catch (e) { save.removeAttribute("aria-disabled"); announce(e.message, { error: true }); }
  });
  return det("לקבל את הביקור גם באימייל (לא חובה)", [el("div", { class: "field" }, el("label", { for: mail.id }, "אימייל"),
    el("span", { class: "hint", id: `m-${a.id}-hint` }, "יישמר אצל בעל המקצוע וישמש לשליחת הפגישה ליומן, עדכונים ותזכורות. ", el("a", { href: "/pages/privacy.html", target: "_blank", rel: "noopener" }, "מדיניות הפרטיות", newWindow())),
    mail, el("span", { class: "error", id: `m-${a.id}-err` })), save]);
}

if (appId && !token) location.replace("/pages/my.html?list=1"); // removed from this phone (an old notification)
else if (!/^[A-Za-z0-9_-]{43}$/.test(token)) { content.replaceChildren(stateBox("error", BAD_LINK)); }
else { guard(content, load); liveRefresh(() => (drawn ? load(null, true) : undefined)); }
