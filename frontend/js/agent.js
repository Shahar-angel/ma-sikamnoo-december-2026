// The voice agent, simulated until round 4: the sentence is typed. One component for every flow:
// text -> the existing ai route -> "הסוכן הבין – עוד לא אושר" card -> "נכון" (confirm, then the returned prefill goes to the normal route) / "לתקן".
// Nothing is saved before "נכון": a proposal is an ai_tasks row; the real routes run only inside `done`.
import { api } from "./api.js";
import { $, announce, clearAnnounce, el, put, showErrors } from "./dom.js";
import { fmtD, fmtDT, grp, row, bdi, q, APPT_KIND } from "./ui.js";
import { routeText } from "./route.js";
import { openForm } from "./openform.js";
import { diagOn, loadProfile } from "./wrap.js";
import { attachMic, canRecord, canServer } from "./voice.js";
import { base, step } from "./steps.js";
import { flowOf, visitKindFor } from "./stage.js";

const NS = "http://www.w3.org/2000/svg";
export function micIcon() {
  const svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
  path.setAttribute("d", "M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V21h2v-3.1A7 7 0 0 0 19 11z");
  svg.append(path);
  return svg;
}

export const NOTE = "אפשר להקליד את מה שהייתם אומרים."; // shown only when the browser cannot record
const post = (path, body) => api(path, { method: "POST", body });
const draftKey = (k) => "ms.draft." + k; // the typed sentence survives a reload or a lost connection; cleared once confirmed
const stored = (k) => { try { return sessionStorage.getItem(draftKey(k)) || ""; } catch { return ""; } };

// ---- the flow ----
// cfg: {kind, label, example, ask(text)->task, describe(task)->[li rows], candidates(task)->[{id,label,sub}]|null, done(task, confirmed, pick), back?}
export function talk(box, cfg, { text = stored(cfg.kind), question = "", note = "", autoMic = false } = {}) {
  clearAnnounce();
  const ta = el("textarea", { id: "say", name: "say", rows: 4, maxlength: 3000, required: true, "aria-required": "true", "aria-describedby": "say-hint say-err" });
  ta.value = text;
  const mic = canRecord() ? el("button", { type: "button", class: "btn secondary mic-btn", id: "say-mic", "aria-label": "הקלטה במקום הקלדה" }, micIcon(), "הקלטה") : null;
  if (mic) note = ""; // the note is only for browsers that cannot record
  const submit = el("button", { type: "submit", class: "btn primary block", id: "say-go" }, "שליחה");
  const form = el("form", { class: "form", novalidate: true, method: "post" },
    el("div", { class: "field" },
      el("label", { for: "say" }, question || cfg.label),
      el("span", { class: "hint", id: "say-hint" }, [note, cfg.example].filter(Boolean).join(" ")),
      ta, el("span", { class: "error", id: "say-err" })),
    mic ? el("div", { class: "row" }, mic) : null, submit, cfg.back ? cfg.back() : null);
  let busy = false;
  // the mic fills the box (added to what is there: a clarifying answer continues the same text) and sends it; nothing is saved before "נכון"
  if (mic) attachMic(mic, (v) => { ta.value = (ta.value.trim() + " " + v).trim(); ta.dispatchEvent(new Event("input", { bubbles: true })); form.requestSubmit(); }, { long: cfg.kind === "propose" || cfg.kind === "home" }); // an opening is dictated: up to 120 s
  ta.addEventListener("input", () => { try { sessionStorage.setItem(draftKey(cfg.kind), ta.value); } catch { /* storage full or blocked: the draft is only a convenience */ } });
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (busy) return;
    const said = ta.value.trim();
    clearAnnounce();
    if (!said) { showErrors([ta], [{ input: ta, message: "יש לכתוב או להגיד משהו" }]); return; }
    busy = true; submit.setAttribute("aria-disabled", "true"); announce("מבינים…");
    try {
      const task = await cfg.ask(said);
      if (task.status === "nav") { // pure navigation: nothing is saved, so no "נכון"; it says where it goes, and the next page puts focus on its heading
        try { sessionStorage.setItem("ms.nav", "1"); } catch { /* ignore */ }
        put(box, el("p", { class: "tag", role: "group", "aria-label": "מעבר" }, `עוברים אל: ${task.label}`)); announce(`עוברים אל ${task.label}`);
        location.assign(task.url); return;
      }
      if (task.status === "notfound") { notFound(box, cfg, task, said); return; } // nobody by that name: say so, with a search box
      if (task.status === "needs_clarification") { talk(box, cfg, { text: task.result.keep === false ? "" : said + " ", question: task.result.question }); return; } // one question; the answer is added to the same text
      if (task.status !== "completed") { announce("לא הצלחתי להבין. אפשר לנסח אחרת.", { error: true }); return; }
      proposal(box, cfg, task, said);
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } // the text stays in the box
    finally { busy = false; submit.removeAttribute("aria-disabled"); }
  });
  box.replaceChildren(form);
  if (question) announce(question);
  ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  if (autoMic && mic && canServer()) { mic.focus(); mic.click(); } // came by the mic: start recording at once (focus stays on the button, which now stops it)
}

// "לא מצאתי לקוח בשם …": the message and a search box (the customers page searches by name, phone or address)
function notFound(box, cfg, task, said) {
  const input = el("input", { id: "nf-q", name: "q", type: "search", maxlength: 60, autocomplete: "off", value: task.query || "" });
  const go = el("button", { type: "submit", class: "btn primary block", id: "nf-go" }, "חיפוש");
  const form = el("form", { class: "form", novalidate: true, method: "get", id: "nf-form" }, el("p", { class: "warn", id: "nf-msg" }, task.question),
    el("div", { class: "field" }, el("label", { for: "nf-q" }, "חיפוש לפי שם, טלפון או כתובת"), input, el("span", { class: "error", id: "nf-q-err" })), go,
    cfg.back ? cfg.back() : null);
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = input.value.trim();
    if (v.length < 2) { showErrors([input], [{ input, message: "יש להזין לפחות 2 תווים" }]); return; }
    location.assign(`/pages/customers.html?${q({ q: v })}`);
  });
  box.replaceChildren(form); announce(task.question, { error: true }); input.focus(); input.select();
}

// cfg.inline (the live conversation): the card is drawn into `box` without taking focus or a history entry, and update(task) refills it
export function proposal(box, cfg, task, said) {
  const cands = cfg.candidates?.(task) || null;
  const many = cands && cands.length > 1;
  const err = el("span", { class: "error", id: "pick-err" });
  const pickers = many ? cands.map((c, i) => el("div", { class: "opt" }, el("input", { type: "radio", name: "pick", id: "pick" + i, value: c.id }), el("label", { for: "pick" + i }, c.label, c.sub ? el("span", { class: "sub" }, " · " + c.sub) : null))) : [];
  const fs = many ? el("fieldset", { class: "choices", "aria-describedby": "pick-err" }, el("legend", {}, task.result.data.question || "מי מהם?"), ...pickers, err) : null;
  const form = cfg.form?.(task); // an editable card (opening): every field can be changed before "נכון"
  const yes = el("button", { type: "button", class: "btn", id: "yes" }, "נכון");
  const fix = el("button", { type: "button", class: "btn", id: "fix" }, "לתקן");
  const card = el("div", { class: "card ai", role: "group", "aria-label": "הסוכן הבין – עוד לא אושר", tabindex: "-1" },
    el("span", { class: "tag" }, "הסוכן הבין – עוד לא אושר"), form ? form.node : el("ul", { class: "receipt" }, ...cfg.describe(task)),
    !form && task.result.engine === "rules" ? el("p", { class: "warn", id: "ai-fallback" }, "הובן בכללים (הבינה המלאכותית לא זמינה)") : null, fs, el("div", { class: "choice" }, yes, fix));
  const approved = task.result.data.question && !many ? el("p", { class: "mut" }, task.result.data.question) : null; // an advisory question that the next screen settles
  let cardId = null;
  if (cfg.inline) put(box, card);
  else {
    base(() => talk(box, cfg, { text: said })); // the sentence is one screen, the card the next: back goes from the card to the sentence, with the text
    const showCard = () => { put(box, card, approved); clearAnnounce(); card.focus(); };
    cardId = step(showCard);
  }
  // announced from a hidden live region inside the card: a visible message above it would push the "נכון" button down 30 ms after it appeared, under the finger
  const live = el("span", { class: "sr-only", role: "status" }); card.append(live);
  setTimeout(() => { live.textContent = "הסוכן הבין. עוד לא אושר. בדקו ולחצו נכון או לתקן."; }, 30);
  let busy = false;
  yes.addEventListener("click", async () => {
    if (busy) return;
    const pick = many ? (card.querySelector("input[name=pick]:checked") || {}).value : undefined;
    if (many && !pick) { err.textContent = "בחרו אחד מהם"; announce("בחרו אחד מהם", { error: true }); card.querySelector("input[name=pick]").focus(); return; }
    const edited = form ? form.read() : undefined;
    if (form && !edited) return; // an error is shown on the field
    err.textContent = ""; busy = true; yes.setAttribute("aria-disabled", "true"); clearAnnounce();
    try {
      cfg.confirming?.();
      const out = await post(`/ai/tasks/${task.id}/confirm`, pick ? { customer_id: pick } : undefined);
      try { sessionStorage.removeItem(draftKey(cfg.kind)); } catch { /* ignore */ }
      await cfg.done(task, out, pick, edited);
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
    finally { busy = false; yes.removeAttribute("aria-disabled"); }
  });
  fix.addEventListener("click", async () => {
    post(`/ai/tasks/${task.id}/dismiss`).catch(() => {}); // housekeeping only: the proposal is dropped
    if (cfg.inline) cfg.fix();
    else if (history.state?.ms === cardId) history.back(); else talk(box, cfg, { text: said }); // the browser's back is the same step
  });
  return { card, yes, form, update(next) {
    post(`/ai/tasks/${task.id}/dismiss`).catch(() => {});
    task = next; form.update(next.result.data);
  } };
}

// ---- the flows ----
const INTENT = { status: "מצב הלקוח", history: "היסטוריית לקוח", period_sum: "כמה נגבה בתקופה", last_job: "העבודה האחרונה" };

export function lookupFlow(extra = {}) {
  return {
    kind: "lookup", label: "מה לברר?", example: "למשל: מה המצב אצל דנה?", ...extra,
    async ask(t) {
      const task = await post("/ai/lookup", { text: t });
      const m = task.status === "needs_clarification" && /^לא מצאתי לקוח בשם (.+)$/.exec(task.result.question || "");
      return m ? { status: "notfound", question: task.result.question, query: m[1] } : task;
    },
    describe(task) {
      const d = task.result.data, rows = [row("מה לראות", INTENT[d.intent])];
      rows.push(row("לקוח", d.candidates.length === 1 ? `${d.candidates[0].full_name}, ${d.candidates[0].address}` : d.query));
      if (d.period) rows.push(row("תקופה", bdi(`${fmtD(d.period.from)} – ${fmtD(new Date(Date.parse(d.period.to) - 60000))}`)));
      return rows;
    },
    candidates: (task) => task.result.data.candidates.map((c) => ({ id: c.id, label: c.full_name, sub: c.address })),
    done(task, out) { const p = out.prefill; location.assign(`/pages/customer.html?${q({ id: p.customer_id, view: p.view, ...(p.from ? { from: p.from, to: p.to } : {}) })}`); },
  };
}

const KIND_LABEL = { part: "חלק", labor: "עבודה", other: "אחר" };
export function proposeFlow(extra = {}) {
  return {
    kind: "propose", label: "מה לומר על העבודה?", example: "למשל: דנה כהן, נזילה, אבוא מחר בעשר, מאה ועוד מע\"מ", ...extra,
    ask: async (t) => { await loadProfile(); return post("/ai/propose-work-order", { text: extra.customer ? `${extra.customer.full_name}. ${t}` : t }); }, // the profile (VAT default) is ready before the card
    form: (task) => openForm(task.result.data),
    describe(task) {
      const d = task.result.data, none = "לא נאמר", rows = [row("לקוח", d.customer_name.value || none), row("טלפון", d.customer_phone.value ? bdi(d.customer_phone.value) : none),
        row("כתובת", d.address.value || none), row("בעיה", d.title.value || none)];
      if (d.diagnosis) rows.push(row(APPT_KIND.diagnosis, bdi(d.diagnosis.local)), row("עלות הביקור", d.diagnosis.net_amount ? bdi(`₪${grp(d.diagnosis.net_amount)}${d.diagnosis.add_vat ? " + מע\"מ" : ""}`) : "בלי תשלום"));
      if (d.work) rows.push(row(APPT_KIND.work, bdi(d.work.local)));
      for (const i of d.items) rows.push(row(`${KIND_LABEL[i.kind] || i.kind}: ${i.description}`, bdi(`₪${grp(i.amount)}`)));
      if (d.items.length) rows.push(row("מע\"מ", d.add_vat ? (d.add_vat_source === "original" ? "יתווסף" : "יתווסף (לא נאמר, בדקו)") : "לא יתווסף"), row("הצעת מחיר", "טיוטה, עוד לא אושרה על ידי הלקוח"));
      return rows;
    },
    done(task, out, pick, edited) { // what is on the card (edited or not) is what opens; the server's prefill is the fallback
      const d = task.result.data, e = edited || { prefill: out.prefill, diagnosis: d.diagnosis, work: d.work };
      sessionStorage.setItem("ms.open", JSON.stringify({ ...e, matches: extra.customer ? [extra.customer] : d.customer_matches, forced: extra.customer?.id || null })); // "עבודה חדשה" from a customer: that customer is already chosen
      location.assign("/pages/open.html");
    },
  };
}

// "קבע אבחון לאלדד ביום שלישי בעשר": a proposal; "נכון" creates the visit on the customer's current job, then the card offers the WhatsApp message.
export function visitFlow(extra = {}) {
  return {
    kind: "visit", label: "איזה ביקור לקבוע?", example: "למשל: קבע ביקור לאלדד ביום שלישי בעשר", ...extra,
    ask: async (t) => { await loadProfile(); return post("/ai/propose-visit", { text: t }); },
    describe(task) {
      const d = task.result.data;
      return [row("לקוח", d.candidates.length === 1 ? `${d.candidates[0].full_name}, ${d.candidates[0].address}` : d.query), row("סוג", APPT_KIND[d.kind === "diagnosis" && diagOn() ? "diagnosis" : "work"]), row("מועד", bdi(d.local))];
    },
    candidates: (task) => task.result.data.candidates.map((c) => ({ id: c.id, label: c.full_name, sub: c.address })),
    async done(task, out) {
      const p = out.prefill, s = await api(`/customers/${p.customer_id}/summary`);
      if (!s.current_work) throw new Error("אין ללקוח הזה עבודה פעילה. אפשר לפתוח עבודה חדשה.");
      const w = s.current_work, [ap, ag] = await Promise.all([api(`/work-orders/${w.id}/appointments?limit=50`), api(`/work-orders/${w.id}/agreements?limit=5`)]);
      const kind = p.kind === "diagnosis" && diagOn() ? "diagnosis" : visitKindFor(flowOf({ status: w.status, appts: ap.items, agreements: ag.items, diag: diagOn() })); // said "אבחון" = a diagnosis; otherwise the stage decides
      await post(`/work-orders/${w.id}/appointments`, { kind, starts_at: p.starts_at });
      location.assign(`/pages/customer.html?${q({ id: p.customer_id })}`); // the card shows the visit as waiting, with "שליחה בוואטסאפ"
    },
  };
}

export function profileFlow(extra = {}) {
  return {
    kind: "profile", label: "ספרו על עצמכם", example: "למשל: קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567", ...extra,
    ask: (t) => post("/ai/propose-profile", { text: t }),
    describe(task) {
      const d = task.result.data, rows = [];
      for (const [k, label] of [["full_name", "שם"], ["business_name", "שם העסק"], ["phone", "טלפון"]]) if (d[k].value) rows.push(row(label, k === "phone" ? bdi(d[k].value) : d[k].value));
      if (typeof d.diagnosis_enabled === "boolean") rows.push(row("ביקורי אבחון", d.diagnosis_enabled ? "פעילים" : "כבויים"));
      return rows;
    },
    async done(task, out) { // PUT replaces the whole profile: what was not said stays as it is
      const cur = await api("/profile");
      await api("/profile", { method: "PUT", body: { full_name: cur.full_name, business_name: cur.business_name, phone: cur.phone, ...out.prefill } }); // the switch of the diagnosis visits is only sent when it was said
      await extra.saved?.();
    },
  };
}

export function rescheduleFlow(appt, extra = {}) {
  const what = `${APPT_KIND[appt.kind]}${appt.customer_name ? " עם " + appt.customer_name : ""}, ${fmtDT(appt.starts_at)}`;
  return {
    kind: "reschedule", label: "למתי להזיז?", example: "למשל: אני מאחר ברבע שעה", ...extra,
    ask: (t) => post(`/appointments/${appt.id}/ai/reschedule`, { text: t }),
    describe(task) {
      const d = task.result.data;
      return [row("פגישה", what), row("מועד חדש", bdi(d.local)), row("אחרי השינוי", d.expected === "stays_confirmed" ? "נשארת מאושרת" : "צריך אישור של הלקוח"), row("למה", d.reasons[0].text)];
    },
    async done(task, out) {
      const { appointment_id, ...body } = out.prefill;
      const r = await post(`/appointments/${appointment_id}/reschedule`, body);
      await extra.saved?.(r);
    },
  };
}

// ---- the voice box: one box for everything; the routing table is in route.js ----
export function homeFlow(extra = {}) {
  let cur = null;
  return {
    kind: "home", label: "מה לומר?", example: "למשל: דנה כהן, נזילה, אבוא מחר בעשר. או: תראה לי את הלקוחות", ...extra,
    async ask(t) {
      const r = routeText(t, extra.page);
      if (r.kind === "nav") return { status: "nav", url: r.url, label: r.label };
      if (r.kind === "ask") return { status: "needs_clarification", result: { question: r.question, keep: r.keep !== false && !!r.keep ? true : false } };
      if (r.kind === "reschedule") {
        const next = (await api(`/appointments?${q({ from: new Date().toISOString() })}`)).items[0];
        if (!next) throw new Error("אין ביקור קרוב להזיז. אפשר לשנות מועד ב\"השבוע שלי\".");
        cur = rescheduleFlow(next, extra);
      } else cur = { lookup: lookupFlow, propose: proposeFlow, profile: profileFlow, visit: visitFlow }[r.kind](extra);
      return cur.ask(r.text || t);
    },
    describe: (task) => cur.describe(task),
    candidates: (task) => cur.candidates?.(task),
    form: (task) => cur.form?.(task),
    done: (task, out, pick, edited) => cur.done(task, out, pick, edited),
  };
}

// The mic + "להקליד במקום" + the hint: the same component on home (big) and on the other pages (compact, still a 48px target).
// slot: where it lives; hide(true|false): hides the rest of the page while the box is open ("one thing per screen").
// agent (LIVE_VOICE on): the big button talks to the app's agent (agentbar.js) and recording and typing are two small links under it;
// on the other screens the agent's bar is the button, so only the two links are here.
export function mountVoice(slot, { page, examples, big = false, hide = () => {}, agent = null }) {
  const mic = el("button", { type: "button", class: big ? "mic" : "btn secondary mic-btn", id: "mic", "aria-label": "לדבר עם הסוכן", "aria-describedby": "mic-hint" }, micIcon(), big ? null : "לדבר");
  const typing = el("button", { type: "button", class: "link", id: "typing" }, "להקליד במקום");
  const hint = el("div", { class: "mic-hint", id: "mic-hint" }, el("span", {}, "אפשר לומר:"), el("ul", {}, ...examples.map((x) => el("li", {}, x))));
  const rec = el("button", { type: "button", class: "link", id: "record" }, "להקליט");
  const drawAgent = () => {
    mic.setAttribute("aria-label", "דברו עם הסוכן"); typing.textContent = "להקליד";
    put(slot, ...(big ? [mic, el("p", { class: "mic-label" }, "דברו עם הסוכן")] : []), el("div", { class: "row agent-alt" }, canRecord() ? rec : null, typing), big ? hint : null);
  };
  // away from home: one slim row (the agent's microphone, one example, typing), so the screen's own content is seen first
  const drawSlim = () => {
    mic.className = "mic-agent"; typing.textContent = "להקליד";
    mic.replaceChildren(micIcon());
    slot.replaceChildren(el("div", { class: "vc-row" }, mic, el("p", { class: "vc-eg", id: "mic-hint" }, "אפשר לומר: ", examples[0]), typing));
  };
  // the guidance line under the microphone: this file only keeps its place (two lines and a 44px button, so nothing jumps when it arrives); the guide writes it or hides it
  const guide = el("div", { class: "vc-guide", id: "agent-guide" }, el("p", { id: "agent-guide-text", "aria-live": "polite" }),
    el("div", { class: "vc-guide-act" }, el("button", { type: "button", class: "btn primary", id: "agent-guide-do", hidden: true }), el("button", { type: "button", class: "link", id: "agent-guide-later", hidden: true }, "לא עכשיו")));
  slot.after(guide);
  const draw = !big ? drawSlim : agent ? drawAgent : () => slot.replaceChildren(...(big ? [mic, el("p", { class: "mic-label" }, "לחצו ודברו")] : [el("div", { class: "row" }, mic, typing)]), ...(big ? [el("div", { class: "row" }, typing)] : []), hint);
  const open = (via) => () => {
    hide(true);
    guide.classList.add("vc-away");
    const back = el("button", { type: "button", class: "link", id: "back" }, "חזרה");
    back.addEventListener("click", () => { draw(); hide(false); guide.classList.remove("vc-away"); ($("#mic") || $("#typing")).focus(); });
    talk(slot, { ...homeFlow({ page }), back: () => back }, { note: NOTE, autoMic: via === "mic" });
  };
  mic.addEventListener("click", agent ? () => agent(open("mic")) : open("mic")); typing.addEventListener("click", open("typing")); rec.addEventListener("click", open("mic"));
  draw();
}

const LIVE_EXAMPLES = { customer: ["\"מה עכשיו?\""], job: ["\"מה שכחתי?\""] }; // the agent's own questions, about the job on the screen
export const EXAMPLES = {
  home: ["פתח עבודה: \"דנה כהן, נזילה…\"", "\"תראה לי את הלקוחות\"", "\"מה השבוע שלי?\"", "\"מה המצב אצל דנה?\""],
  customers: ["\"חפש את משה\"", "\"תפתח את דנה כהן\"", "\"מה השבוע שלי?\""],
  customer: ["\"כמה גביתי מדנה השנה?\"", "\"קבע ביקור לדנה ביום שלישי בעשר\"", "\"תראה לי את הלקוחות\""],
  appointments: ["\"אני מאחר ברבע שעה\"", "\"תראה לי את הלקוחות\""],
  job: ["\"מה השבוע שלי?\"", "\"תראה לי את הלקוחות\""],
};

// The compact voice box above a page's content (customers, a customer card, appointments, a job file).
export function voiceOn(page) {
  const content = $("#content"), slot = el("div", { id: "voice", class: "voice-compact" });
  content.before(slot);
  // with the agent, the microphone starts it (its idle bar is hidden here, css); where it cannot run, the microphone records as usual
  const press = (record) => { const a = window.top.document.querySelector("#agent-start"); if (a) a.click(); else record(); };
  const examples = (window.MS_CONFIG.live && LIVE_EXAMPLES[page]) || EXAMPLES[page];
  mountVoice(slot, { page, examples, hide: (h) => { content.hidden = h; }, agent: window.MS_CONFIG.live ? press : null });
}
