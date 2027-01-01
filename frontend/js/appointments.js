// appointments.html, "השבוע שלי": the visits the customers approved, seven days from today (arrows move by a week). On a phone: a strip of days and the
// chosen day as a timeline; on a wide screen the seven days side by side. A press on a visit opens its actions: job file, navigation, WhatsApp, move, cancel, reminders, calendar file.
// The 30-minute rule is the database's: the answer's status says what happened.
import { api, download } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading, openSheet, put, showErrors, stateBox } from "./dom.js";
import { rescheduleFlow, talk, voiceOn } from "./agent.js";
import { agentMic, boot, APPT_KIND, bdi, dayStart, fmtD, fmtDT, fmtT, guard, ilDate, ilInstant, lasts, money, newWindow, q, stateTag, liveRefresh } from "./ui.js";
import { connectButton, reconnectBox } from "./gcal.js";
import { requestedBox } from "./reqtime.js";
import { visitFields, waUrl } from "./visit.js";
import { dayKey, until, weekDays, weekRange } from "./week.js";

const content = $("#content");
const post = (path, body) => api(path, { method: "POST", body });
const ESTIMATE = { approved: ["ok", "הצעה אושרה"], pending: ["hold", "הצעה מחכה לתשובה"], rejected: ["act", "הצעה לא אושרה"], after_diagnosis: ["hold", "הצעה אחרי האבחון"] };
const kindWord = (k) => (k === "diagnosis" ? "אבחון" : "עבודה");
const DAY_NAMES = { "א'": "ראשון", "ב'": "שני", "ג'": "שלישי", "ד'": "רביעי", "ה'": "חמישי", "ו'": "שישי", "ש'": "שבת" };

let offset = 0, chosen = null; // which week, and which of its days is shown on a phone

const list = async (from, to) => (await api(`/appointments?${q({ from, to, limit: 100 })}`)).items;

let shown = "";
// silent: a refresh while the week is open; it re-draws only when something changed
async function load(silent = false) {
  const days = weekDays(offset), range = weekRange(days), t = ilDate(), today = dayStart(t.y, t.m, t.d);
  // the week on the screen, and what is ahead from today (for "הבא בתור" and for what still waits for approval)
  const [week, ahead, cal] = await Promise.all([list(range.from, range.to), list(today, dayStart(t.y, t.m, t.d + 90)), api("/calendar/google")]);
  const sig = JSON.stringify([week, ahead, cal]);
  if (silent === true && sig === shown) return;
  shown = sig;
  const confirmed = week.filter((a) => a.status === "confirmed");
  const waiting = ahead.filter((a) => a.status === "proposed" && Date.parse(a.starts_at) > Date.now()).length;
  const next = offset === 0 ? ahead.find((a) => a.status === "confirmed" && Date.parse(a.starts_at) > Date.now()) : null;
  const of = (key) => confirmed.filter((a) => dayKey(a.starts_at) === key);
  if (!days.some((d) => d.key === chosen)) chosen = (days.find((d) => of(d.key).length) || days[0]).key;
  if (offset === 0 && !of(chosen).length && !load.picked) chosen = days[0].key; // this week opens on today
  content.replaceChildren(...[
    waiting ? el("a", { class: "wk-waiting", id: "wk-waiting", href: "/pages/customers.html?tab=customer" }, waiting === 1 ? "ביקור אחד מחכה לאישור" : `${waiting} ביקורים מחכים לאישור`) : null,
    weekBar(days),
    strip(days, of),
    next ? nextCard(next) : null,
    el("div", { class: "wk-days" }, ...days.map((d) => dayColumn(d, of(d.key), days, of, next))),
    confirmed.length ? null : el("div", { class: "form", id: "wk-empty" }, stateBox("empty", "אין ביקורים מאושרים בשבוע הזה."), el("a", { class: "btn secondary block", href: "/pages/customers.html" }, "ללקוחות, לקביעת מועד")),
    calendarRow(cal)].filter(Boolean));
}

function weekBar(days) {
  const move = (id, text, to, label) => {
    const b = el("button", { type: "button", class: "btn secondary", id, ...(label ? { "aria-label": label } : {}) }, text);
    b.addEventListener("click", async () => { offset = to(); chosen = null; load.picked = false; await guard(content, load); document.getElementById(id)?.focus(); });
    return b;
  };
  const from = days[0], to = days[6];
  return el("div", { class: "wk-bar" }, move("wk-prev", "‹ קודם", () => offset - 1, "שבוע קודם"), el("p", { class: "wk-range", id: "wk-range" }, bdi(`${from.d}.${from.m} – ${to.d}.${to.m}`)),
    move("wk-next", "הבא ›", () => offset + 1, "שבוע הבא"), offset ? move("wk-today", "היום", () => 0) : null);
}

function select(key, days) {
  chosen = key; load.picked = true;
  for (const b of content.querySelectorAll(".wk-strip button")) b.setAttribute("aria-pressed", String(b.dataset.day === key));
  for (const c of content.querySelectorAll(".wk-day")) c.classList.toggle("is-chosen", c.dataset.day === key);
  const n = content.querySelector(".wk-next");
  n?.classList.toggle("dup", n.dataset.day === key);
}

function strip(days, of) {
  return el("div", { class: "wk-strip", role: "group", "aria-label": "בחירת יום" }, ...days.map((d) => {
    const n = of(d.key).length;
    const b = el("button", { type: "button", "data-day": d.key, "aria-pressed": String(d.key === chosen), class: d.today ? "today" : "" },
      el("span", { class: "l" }, d.letter), " ", el("span", { class: "d" }, String(d.d)), " ", el("span", { class: "c", "aria-hidden": "true" }, n ? String(n) : "·"),
      el("span", { class: "sr-only" }, ` יום ${DAY_NAMES[d.letter]}, ${n === 1 ? "ביקור אחד" : n ? `${n} ביקורים` : "אין ביקורים"}${d.today ? ", היום" : ""}`));
    b.addEventListener("click", () => select(d.key, days));
    return b;
  }));
}

function dayColumn(d, visits, days, of, next) {
  const title = `${d.today ? "היום, " : ""}יום ${DAY_NAMES[d.letter]} ${d.d}.${d.m}`;
  const later = days.find((x) => x.key > d.key && of(x.key).length);
  let empty = null;
  if (!visits.length) {
    empty = el("div", { class: "form wk-none" }, el("p", { class: "mut" }, "אין ביקורים ביום הזה."));
    if (later) {
      const go = el("button", { type: "button", class: "btn secondary block" }, `לביקור הבא, יום ${DAY_NAMES[later.letter]} ${later.d}.${later.m}`);
      go.addEventListener("click", () => { select(later.key, days); content.querySelector(`.wk-day[data-day="${later.key}"] button`)?.focus(); });
      empty.append(go);
    }
  }
  return el("section", { class: `wk-day${d.key === chosen ? " is-chosen" : ""}`, "data-day": d.key, "aria-labelledby": `day-${d.key}` }, el("h2", { id: `day-${d.key}`, class: d.today ? "today" : "" }, title),
    visits.length ? el("ol", { class: "wk-list", "aria-label": `הביקורים של ${title}` }, ...visits.map((a) => slot(a, next))) : empty);
}

const estimateTag = (a) => (ESTIMATE[a.estimate] ? stateTag(...ESTIMATE[a.estimate]) : null);
const ids = (a) => ({ customer_id: a.customer_id, work_order_id: a.work_order_id, appointment_id: a.id });
const address = (a) => a.location || a.address || "";

function slotBody(a) {
  return [el("span", { class: "name" }, a.customer_name || "לקוח"), address(a) ? el("span", { class: "sub" }, address(a)) : null,
    el("span", { class: "sub" }, [kindWord(a.kind), a.work_order_title].filter(Boolean).join(" · ")),
    a.note ? el("span", { class: "wk-note" }, "הערה: ", a.note) : null,
    a.fee_total ? el("span", { class: "sub" }, "ביקור בתשלום: ", money(a.fee_total)) : null,
    el("span", { class: "wk-tags" }, stateTag("ok", "מועד אושר"), estimateTag(a))];
}

function slot(a, next) {
  // on the day that is open the next visit is this row itself, so the card above is not shown (css)
  const b = el("button", { type: "button", class: "wk-open" }, a.id === next?.id ? el("strong", { class: "wk-soon" }, "הבא בתור: ", until(a.starts_at)) : null, ...slotBody(a), el("span", { class: "sr-only" }, ` בשעה ${fmtT(a.starts_at)}, פרטים ופעולות`));
  b.addEventListener("click", () => details(a, b));
  return el("li", { "data-id": a.id, class: "wk-slot" }, el("span", { class: "wk-time" }, bdi(fmtT(a.starts_at)), el("small", {}, "עד ", bdi(fmtT(new Date(Date.parse(a.starts_at) + a.duration_minutes * 60000).toISOString())))), el("div", { class: "card wk-card st-border-ok" }, b, agentMic(ids(a), a.customer_name || "לקוח")));
}

function nextCard(a) {
  const b = el("button", { type: "button", class: "wk-open" }, ...slotBody(a), el("span", { class: "sr-only" }, " פרטים ופעולות"));
  b.addEventListener("click", () => details(a, b));
  const day = dayKey(a.starts_at), inWeek = weekDays(offset).some((d) => d.key === day);
  return el("div", { class: `card wk-next${day === chosen ? " dup" : ""}${inWeek ? " in-week" : ""}`, "data-day": day, role: "group", "aria-labelledby": "wk-next-h" }, el("h2", { id: "wk-next-h" }, "הבא בתור: ", until(a.starts_at)),
    el("p", { class: "wk-when" }, bdi(fmtT(a.starts_at)), dayKey(a.starts_at) === dayKey(new Date().toISOString()) ? "" : ` · ${fmtD(a.starts_at)}`), el("div", { class: "with-mic" }, b, agentMic(ids(a), a.customer_name || "לקוח")));
}

function details(a, opener) {
  const link = (id, text, href, outside) => el("a", { class: "btn secondary block", id, href, ...(outside ? { target: "_blank", rel: "noopener" } : {}) }, text, outside ? newWindow() : null);
  const act = (id, text, fn) => { const b = el("button", { type: "button", class: "btn secondary block", id }, text); b.addEventListener("click", () => { dlg.close(); fn(a, opener); }); return b; };
  const ics = el("button", { type: "button", class: "btn secondary block", id: "d-ics" }, "הורדת קובץ יומן");
  const wa = waUrl(a.customer_phone, `שלום ${a.customer_name || ""}, `);
  const dlg = openSheet(a.customer_name || "ביקור", el("div", { class: "form" },
    el("p", {}, `${APPT_KIND[a.kind] || a.kind}, `, bdi(fmtDT(a.starts_at)), `, משך: ${lasts(a.duration_minutes)}`), a.note ? el("p", {}, "הערה: ", a.note) : null, address(a) ? el("p", {}, address(a)) : null,
    a.work_order_title ? el("p", { class: "mut" }, a.work_order_title) : null,
    link("d-job", "לתיק העבודה", `/pages/job.html?${q({ id: a.work_order_id })}`),
    address(a) ? link("d-nav", "ניווט", `https://www.google.com/maps/search/?${q({ api: 1, query: address(a) })}`, true) : null,
    wa ? link("d-wa", "וואטסאפ", wa, true) : null,
    act("d-move", "שינוי מועד", rescheduleSheet), act("d-remind", "תזכורות", remindersSheet), ics, act("d-cancel", "ביטול הביקור", cancelSheet)), opener);
  ics.addEventListener("click", async () => {
    try { await download(`/appointments/${a.id}/calendar.ics`, "appointment.ics", "text/calendar"); announce("✓ הקובץ הורד"); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
  });
}

async function changed(message) {
  await guard(content, load);
  announce(message);
  focusHeading();
}

function rescheduleSheet(a, opener) {
  const base = Date.parse(a.starts_at);
  const apply = async (iso, dlg) => {
    clearAnnounce();
    try {
      const r = await post(`/appointments/${a.id}/reschedule`, { version: a.version, starts_at: iso });
      dlg.close();
      await changed(`✓ המועד שונה ל-${fmtDT(r.starts_at)}. ${r.status === "confirmed" ? "הביקור נשאר מאושר." : "הלקוח צריך לאשר את המועד החדש."}`);
    } catch (e) {
      if (e.status === 401) return;
      if (e.refetch) { dlg.close(); await guard(content, load); } // 409: someone changed it; show what is there now, then say so on the page (the sheet is gone)
      announce(e.message, { error: true });
    }
  };
  const quick = [["באיחור של רבע שעה", 15], ["באיחור של חצי שעה", 30], ["שעה אחרי", 60], ["מחר באותה שעה", 24 * 60]];
  const box = el("div", { class: "form" }), edit = el("div", { class: "form", id: "rs-edit" });
  const ask = requestedBox(a, edit); // the customer asked for another time: shown first, accepted in one tap
  const when = visitFields({ kind: a.kind, iso: a.starts_at, none: false, id: "mv", only: a.kind, skip: a.id });
  const save = el("button", { type: "button", class: "btn secondary block" }, "שמירת המועד");
  const say = el("button", { type: "button", class: "btn secondary block" }, "לומר או להקליד במקום");
  const talkBox = el("div", {});
  const dlg = openSheet("שינוי מועד", box, opener);
  const buttons = quick.map(([t, min]) => { const b = el("button", { type: "button", class: "btn secondary block" }, t); b.addEventListener("click", () => apply(new Date(base + min * 60000).toISOString(), dlg)); return b; });
  edit.append(el("p", { class: "mut" }, `עכשיו: ${fmtDT(a.starts_at)}`), ...buttons,
    when.node, save, say, talkBox);
  box.append(...(ask ? [ask.node] : []), edit);
  if (ask) ask.accept.addEventListener("click", () => apply(a.requested_starts_at, dlg));
  save.addEventListener("click", () => {
    const v = when.read();
    if (!v) return;
    if (!v.kind) { const d = document.getElementById("mv-date"); showErrors([d], [{ input: d, message: "יש להזין תאריך ושעה" }]); return; }
    apply(v.starts_at, dlg);
  });
  say.addEventListener("click", () => {
    say.hidden = true;
    talk(talkBox, rescheduleFlow(a, { saved: async (r) => { dlg.close(); await changed(`✓ המועד שונה ל-${fmtDT(r.starts_at)}. ${r.status === "confirmed" ? "הביקור נשאר מאושר." : "הלקוח צריך לאשר את המועד החדש."}`); } }));
  });
}

function cancelSheet(a, opener) {
  const yes = el("button", { type: "button", class: "btn" }, "כן, לבטל"), no = el("button", { type: "button", class: "btn" }, "לא, להשאיר");
  const dlg = openSheet("לבטל את הביקור?", el("div", { class: "form" }, el("p", {}, `${APPT_KIND[a.kind]} ${a.customer_name || ""}, ${fmtDT(a.starts_at)}. הביטול לא נשלח ללקוח אוטומטית.`), el("div", { class: "choice" }, yes, no)), opener);
  no.addEventListener("click", () => dlg.close());
  yes.addEventListener("click", async () => {
    yes.setAttribute("aria-disabled", "true");
    try { await post(`/appointments/${a.id}/cancel`, { version: a.version }); dlg.close(); await changed("✓ הביקור בוטל"); }
    catch (e) { yes.removeAttribute("aria-disabled"); if (e.status === 401) return; if (e.refetch) { dlg.close(); await guard(content, load); } announce(e.message, { error: true }); }
  });
  no.focus();
}

const R_KIND = { day_before: "יום לפני", hours_before: "שעות לפני", response: "תשובת הלקוח", invite: "זימון ליומן", changed: "שינוי מועד", cancelled: "ביטול" }, R_WHO = { customer: "ללקוח", professional: "אליכם" };
const R_STATUS = { pending: "ממתינה", sending: "בשליחה", sent: "נשלחה", failed: "נכשלה", unknown: "לא ידוע אם נשלחה", cancelled: "בוטלה", skipped: "דולגה" };
const R_CH = { sms: "מסרון", email: "אימייל" };
const R_SKIP = { blocked: "אי אפשר לשלוח ללקוח הזה הודעות", stale: "הביקור השתנה", channel_off: "ערוץ כבוי", not_allowed: "מצב בדיקה, הנמען לא ברשימה", no_destination: "אין טלפון או אימייל", push_delivered: "קיבלתם התראה", phone_unverified: "מסרון אליכם עוד לא פעיל, הטלפון לא אומת", cap_appointment: "מכסת ההודעות לפגישה מלאה", cap_destination: "המכסה היומית לנמען מלאה", cap_owner: "המכסה היומית שלכם מלאה", cap_global: "המכסה היומית מלאה" };
// a text message to the professional is never sent (the phone is not verified), so a waiting one must not read as a promise
const rStatus = (i) => i.status === "pending" && i.audience === "professional" && i.channel === "sms" ? "לא תישלח: " + R_SKIP.phone_unverified
  : (i.status === "skipped" && R_SKIP[i.error_code] && "לא נשלחה: " + R_SKIP[i.error_code]) || R_STATUS[i.status] || i.status;
async function remindersSheet(a, opener) {
  const body = el("div", { class: "form" }, stateBox("loading", "טוענים…"));
  openSheet("תזכורות", body, opener);
  try {
    const r = await api(`/appointments/${a.id}/reminders`);
    const link = r.copy_text ? waUrl(a.customer_phone, r.copy_text) : null;
    const send = r.copy_text ? (link ? el("a", { class: "btn secondary block", id: "remind-wa", href: link, target: "_blank", rel: "noopener" }, "שליחת התזכורת ללקוח בוואטסאפ", newWindow()) : el("p", { class: "warn" }, "אין טלפון תקין ללקוח, ולכן אי אפשר לשלוח בוואטסאפ.")) : null;
    put(body,
      el("p", {}, `יום לפני: ${r.prefs.day_before ? "כן" : "לא"} · שעות לפני: ${r.prefs.hours_before ? r.prefs.hours_before : "כבוי"}`),
      el("p", { class: "mut", id: "remind-pro" }, "אליכם התזכורות מגיעות באימייל. מסרון לטלפון שלכם עוד לא פעיל."),
      r.items.length ? el("ul", { class: "list" }, ...r.items.map((i) => el("li", { class: "item" }, `${R_WHO[i.audience] || i.audience}, ${R_KIND[i.kind] || i.kind} (${R_CH[i.channel] || i.channel}): `, bdi(fmtDT(i.send_at)), ` · ${rStatus(i)}${i.simulated ? " (הדמיה)" : ""}`))) : el("p", { class: "mut" }, "אין תזכורות בתור."),
      r.copy_text ? el("div", { class: "card" }, el("span", { class: "tag" }, "הודעה לשליחה ללקוח"), el("p", {}, r.copy_text)) : null, send);
  } catch (e) { if (e.status !== 401) body.replaceChildren(stateBox(e.retry ? "offline" : "error", e.message)); }
}


// one quiet line at the end
function calendarRow(s) {
  const row = el("div", { class: "wk-gcal", role: "group", "aria-labelledby": "gcal-h" }, el("h2", { id: "gcal-h" }, "יומן Google"));
  if (!s.configured) row.append(el("p", {}, "החיבור ליומן Google עוד לא מוגדר."));
  else if (!s.connected) row.append(el("p", {}, "לא מחובר. ביקורים מאושרים יישמרו ביומן אחרי החיבור."), connectButton());
  else {
    const b = el("button", { type: "button", class: "link", id: "gcal-off" }, "ניתוק היומן");
    b.addEventListener("click", async () => {
      try { await api("/calendar/google", { method: "DELETE" }); await changed("✓ היומן נותק. מה ששמרנו ביומן נשאר שם."); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
    });
    if (s.status === "needs_reconnect") row.append(...reconnectBox(), b);
    else row.append(el("p", {}, "✓ מחובר ליומן Google", s.last_error ? ". הייתה תקלה בסנכרון האחרון." : "."), b);
  }
  return row;
}

// started last: every const above is initialised before the first screen runs
if (boot("appointments")) { voiceOn("appointments"); guard(content, load); liveRefresh(load); }
