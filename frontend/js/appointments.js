// appointments.html: my appointments (next 31 days). Reschedule in two taps (or by a typed sentence), cancel with a question first,
// reminders, calendar file, Google Calendar. The 30-minute rule is the database's: the answer's status says what happened.
import { api, download } from "./api.js";
import { $, announce, clearAnnounce, el, focusHeading, openSheet, put, showErrors, stateBox } from "./dom.js";
import { rescheduleFlow, talk, voiceOn } from "./agent.js";
import { boot, APPT_KIND, APPT_STATUS, bdi, dayStart, fmtDT, guard, ilDate, ilInstant, newWindow, q } from "./ui.js";
import { requestedBox } from "./reqtime.js";
import { waUrl } from "./visit.js";

const content = $("#content");


const post = (path, body) => api(path, { method: "POST", body });

async function load() {
  const t = ilDate();
  const [list, cal] = await Promise.all([api(`/appointments?${q({ from: dayStart(t.y, t.m, t.d), to: dayStart(t.y, t.m, t.d + 31), limit: 100 })}`), api("/calendar/google")]);
  const items = list.items;
  content.replaceChildren(
    items.length ? el("ul", { class: "list", "aria-label": "הפגישות הקרובות" }, ...items.map(rowOf)) : stateBox("empty", "אין פגישות ב-31 הימים הקרובים."),
    calendarCard(cal));
}

function rowOf(a) {
  const move = el("button", { type: "button", class: "btn secondary" }, "שינוי מועד"), more = el("button", { type: "button", class: "btn secondary" }, "עוד");
  const who = `${APPT_KIND[a.kind] || a.kind}${a.customer_name ? " · " + a.customer_name : ""}`;
  move.setAttribute("aria-label", `שינוי מועד: ${who}, ${fmtDT(a.starts_at)}`); more.setAttribute("aria-label", `עוד פעולות: ${who}, ${fmtDT(a.starts_at)}`);
  move.addEventListener("click", () => rescheduleSheet(a, move)); more.addEventListener("click", () => moreSheet(a, more));
  return el("li", { "data-id": a.id }, el("div", { class: "item" }, el("span", { class: "name" }, who), el("span", { class: "sub" }, bdi(fmtDT(a.starts_at)), " · ", APPT_STATUS[a.status] || a.status),
    a.work_order_title ? el("span", { class: "sub" }, a.work_order_title) : null, el("div", { class: "row" }, move, more)));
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
      await changed(`✓ המועד שונה ל-${fmtDT(r.starts_at)}. ${r.status === "confirmed" ? "הפגישה נשארה מאושרת." : "הלקוח צריך לאשר את המועד החדש."}`);
    } catch (e) {
      if (e.status === 401) return;
      if (e.refetch) { dlg.close(); await guard(content, load); } // 409: someone changed it; show what is there now, then say so on the page (the sheet is gone)
      announce(e.message, { error: true });
    }
  };
  const quick = [["באיחור של רבע שעה", 15], ["באיחור של חצי שעה", 30], ["שעה אחרי", 60], ["מחר באותה שעה", 24 * 60]];
  const box = el("div", { class: "form" }), edit = el("div", { class: "form", id: "rs-edit" });
  const ask = requestedBox(a, edit); // the customer asked for another time: shown first, accepted in one tap
  const when = el("input", { id: "when", name: "when", type: "datetime-local", "aria-describedby": "when-err" });
  const save = el("button", { type: "button", class: "btn secondary block" }, "שמירת המועד");
  const say = el("button", { type: "button", class: "btn secondary block" }, "לומר או להקליד במקום");
  const talkBox = el("div", {});
  const dlg = openSheet("שינוי מועד", box, opener);
  const buttons = quick.map(([t, min]) => { const b = el("button", { type: "button", class: "btn secondary block" }, t); b.addEventListener("click", () => apply(new Date(base + min * 60000).toISOString(), dlg)); return b; });
  edit.append(el("p", { class: "mut" }, `עכשיו: ${fmtDT(a.starts_at)}`), ...buttons,
    el("div", { class: "field" }, el("label", { for: "when" }, "מועד אחר"), when, el("span", { class: "error", id: "when-err" })), save, say, talkBox);
  box.append(...(ask ? [ask.node] : []), edit);
  if (ask) ask.accept.addEventListener("click", () => apply(a.requested_starts_at, dlg));
  save.addEventListener("click", () => {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(when.value);
    if (!m) { showErrors([when], [{ input: when, message: "יש לבחור תאריך ושעה" }]); return; }
    showErrors([when], []);
    apply(ilInstant(+m[1], +m[2], +m[3], +m[4], +m[5]), dlg);
  });
  say.addEventListener("click", () => {
    say.hidden = true;
    talk(talkBox, rescheduleFlow(a, { saved: async (r) => { dlg.close(); await changed(`✓ המועד שונה ל-${fmtDT(r.starts_at)}. ${r.status === "confirmed" ? "הפגישה נשארה מאושרת." : "הלקוח צריך לאשר את המועד החדש."}`); } }));
  });
}

function moreSheet(a, opener) {
  const ics = el("button", { type: "button", class: "btn secondary block" }, "הורדת קובץ יומן");
  const rem = el("button", { type: "button", class: "btn secondary block" }, "תזכורות");
  const cancel = el("button", { type: "button", class: "btn secondary block", disabled: a.status === "cancelled" || null }, "ביטול הפגישה");
  const dlg = openSheet("פעולות לפגישה", el("div", { class: "form" }, ics, rem, cancel), opener);
  ics.addEventListener("click", async () => {
    try { await download(`/appointments/${a.id}/calendar.ics`, "appointment.ics", "text/calendar"); announce("✓ הקובץ הורד"); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
  });
  rem.addEventListener("click", () => { dlg.close(); remindersSheet(a, opener); });
  cancel.addEventListener("click", () => { dlg.close(); cancelSheet(a, opener); });
}

function cancelSheet(a, opener) {
  const yes = el("button", { type: "button", class: "btn" }, "כן, לבטל"), no = el("button", { type: "button", class: "btn" }, "לא, להשאיר");
  const dlg = openSheet("לבטל את הפגישה?", el("div", { class: "form" }, el("p", {}, `${APPT_KIND[a.kind]} ${a.customer_name || ""}, ${fmtDT(a.starts_at)}. הביטול לא נשלח ללקוח אוטומטית.`), el("div", { class: "choice" }, yes, no)), opener);
  no.addEventListener("click", () => dlg.close());
  yes.addEventListener("click", async () => {
    yes.setAttribute("aria-disabled", "true");
    try { await post(`/appointments/${a.id}/cancel`, { version: a.version }); dlg.close(); await changed("✓ הפגישה בוטלה"); }
    catch (e) { yes.removeAttribute("aria-disabled"); if (e.status === 401) return; if (e.refetch) { dlg.close(); await guard(content, load); } announce(e.message, { error: true }); }
  });
  no.focus();
}

const R_KIND = { day_before: "יום לפני", hours_before: "שעות לפני", response: "תשובת הלקוח", changed: "שינוי מועד", cancelled: "ביטול" }, R_WHO = { customer: "ללקוח", professional: "אליכם" };
const R_STATUS = { pending: "ממתינה", sending: "בשליחה", sent: "נשלחה", failed: "נכשלה", unknown: "לא ידוע אם נשלחה", cancelled: "בוטלה", skipped: "דולגה" };
const R_CH = { sms: "מסרון", email: "אימייל" };
const R_SKIP = { blocked: "אי אפשר לשלוח ללקוח הזה הודעות", stale: "הפגישה השתנתה", channel_off: "ערוץ כבוי", not_allowed: "מצב בדיקה, הנמען לא ברשימה", no_destination: "אין טלפון או אימייל", push_delivered: "קיבלתם התראה", phone_unverified: "מסרון אליכם עוד לא פעיל, הטלפון לא אומת", cap_appointment: "מכסת ההודעות לפגישה מלאה", cap_destination: "המכסה היומית לנמען מלאה", cap_owner: "המכסה היומית שלכם מלאה", cap_global: "המכסה היומית מלאה" };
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

function calendarCard(s) {
  const card = el("div", { class: "card", role: "group", "aria-labelledby": "gcal-h" }, el("h2", { id: "gcal-h" }, "יומן Google"));
  if (!s.configured) card.append(el("p", {}, "החיבור ליומן Google עוד לא מוגדר. כשיוגדר, הפגישות יישמרו ביומן שלכם."));
  else if (!s.connected) {
    const b = el("button", { type: "button", class: "btn secondary block" }, "חיבור ליומן Google");
    b.addEventListener("click", async () => {
      b.setAttribute("aria-disabled", "true");
      try {
        const { auth_url } = await post("/calendar/google/start");
        if (!/^https:\/\/accounts\.google\.com\//.test(auth_url)) throw new Error("כתובת החיבור אינה תקינה");
        location.assign(auth_url);
      } catch (e) { b.removeAttribute("aria-disabled"); if (e.status !== 401) announce(e.message, { error: true }); }
    });
    card.append(el("p", {}, "לא מחובר. הפגישות המאושרות יישמרו ביומן אחרי החיבור."), b);
  } else {
    const b = el("button", { type: "button", class: "btn secondary block" }, "ניתוק היומן");
    b.addEventListener("click", async () => {
      try { await api("/calendar/google", { method: "DELETE" }); await changed("✓ היומן נותק. מה ששמרנו ביומן נשאר שם."); } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
    });
    card.append(el("p", {}, "✓ מחובר ליומן Google", s.last_error ? ". הייתה תקלה בסנכרון האחרון." : "."), b);
  }
  return card;
}

// started last: every const above is initialised before the first screen runs
if (boot("appointments")) { voiceOn("appointments"); guard(content, load); }
