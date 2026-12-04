// The voice agent, simulated until round 4: the sentence is typed. One component for every flow:
// text -> the existing ai route -> "הסוכן הבין – עוד לא אושר" card -> "נכון" (confirm, then the returned prefill goes to the normal route) / "לתקן".
// Nothing is saved before "נכון": a proposal is an ai_tasks row; the real routes run only inside `done`.
import { api } from "./api.js";
import { announce, clearAnnounce, el, put, showErrors } from "./dom.js";
import { fmtD, fmtDT, row, bdi, q, APPT_KIND } from "./ui.js";

const NS = "http://www.w3.org/2000/svg";
export function micIcon() {
  const svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
  path.setAttribute("d", "M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V21h2v-3.1A7 7 0 0 0 19 11z");
  svg.append(path);
  return svg;
}

export const NOTE = "ההקלטה האמיתית תגיע בהמשך. בינתיים הקלידו את מה שהייתם אומרים.";
const post = (path, body) => api(path, { method: "POST", body });
const draftKey = (k) => "ms.draft." + k; // the typed sentence survives a reload or a lost connection; cleared once confirmed
const stored = (k) => { try { return sessionStorage.getItem(draftKey(k)) || ""; } catch { return ""; } };

// ---- the flow ----
// cfg: {kind, label, example, ask(text)->task, describe(task)->[li rows], candidates(task)->[{id,label,sub}]|null, done(task, confirmed, pick), back?}
export function talk(box, cfg, { text = stored(cfg.kind), question = "", note = "" } = {}) {
  clearAnnounce();
  const ta = el("textarea", { id: "say", name: "say", rows: 4, maxlength: 2000, required: true, "aria-required": "true", "aria-describedby": "say-hint say-err" });
  ta.value = text;
  const submit = el("button", { type: "submit", class: "btn primary block", id: "say-go" }, "שליחה");
  const form = el("form", { class: "form", novalidate: true, method: "post" },
    el("div", { class: "field" },
      el("label", { for: "say" }, question || cfg.label),
      el("span", { class: "hint", id: "say-hint" }, [note, cfg.example].filter(Boolean).join(" ")),
      ta, el("span", { class: "error", id: "say-err" })),
    submit, cfg.back ? cfg.back() : null);
  let busy = false;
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
      if (task.status === "needs_clarification") { talk(box, cfg, { text: said + " ", question: task.result.question }); return; } // one question; the answer is added to the same text
      if (task.status !== "completed") { announce("לא הצלחתי להבין. אפשר לנסח אחרת.", { error: true }); return; }
      proposal(box, cfg, task, said);
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); } // the text stays in the box
    finally { busy = false; submit.removeAttribute("aria-disabled"); }
  });
  box.replaceChildren(form);
  if (question) announce(question);
  ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
}

function proposal(box, cfg, task, said) {
  const cands = cfg.candidates?.(task) || null;
  const many = cands && cands.length > 1;
  const err = el("span", { class: "error", id: "pick-err" });
  const pickers = many ? cands.map((c, i) => el("div", { class: "opt" }, el("input", { type: "radio", name: "pick", id: "pick" + i, value: c.id }), el("label", { for: "pick" + i }, c.label, c.sub ? el("span", { class: "sub" }, " · " + c.sub) : null))) : [];
  const fs = many ? el("fieldset", { class: "choices", "aria-describedby": "pick-err" }, el("legend", {}, task.result.data.question || "מי מהם?"), ...pickers, err) : null;
  const yes = el("button", { type: "button", class: "btn", id: "yes" }, "נכון");
  const fix = el("button", { type: "button", class: "btn", id: "fix" }, "לתקן");
  const card = el("div", { class: "card ai", role: "group", "aria-label": "הסוכן הבין – עוד לא אושר", tabindex: "-1" },
    el("span", { class: "tag" }, "הסוכן הבין – עוד לא אושר"), el("ul", { class: "receipt" }, ...cfg.describe(task)), fs, el("div", { class: "choice" }, yes, fix));
  const approved = task.result.data.question && !many ? el("p", { class: "mut" }, task.result.data.question) : null; // an advisory question that the next screen settles
  put(box, card, approved);
  clearAnnounce(); card.focus(); announce("הסוכן הבין. עוד לא אושר. בדקו ולחצו נכון או לתקן.");
  let busy = false;
  yes.addEventListener("click", async () => {
    if (busy) return;
    const pick = many ? (card.querySelector("input[name=pick]:checked") || {}).value : undefined;
    if (many && !pick) { err.textContent = "בחרו אחד מהם"; announce("בחרו אחד מהם", { error: true }); card.querySelector("input[name=pick]").focus(); return; }
    err.textContent = ""; busy = true; yes.setAttribute("aria-disabled", "true"); clearAnnounce();
    try {
      const out = await post(`/ai/tasks/${task.id}/confirm`, pick ? { customer_id: pick } : undefined);
      try { sessionStorage.removeItem(draftKey(cfg.kind)); } catch { /* ignore */ }
      await cfg.done(task, out, pick);
    } catch (e) { if (e.status !== 401) announce(e.message, { error: true }); }
    finally { busy = false; yes.removeAttribute("aria-disabled"); }
  });
  fix.addEventListener("click", async () => {
    post(`/ai/tasks/${task.id}/dismiss`).catch(() => {}); // housekeeping only: the proposal is dropped
    talk(box, cfg, { text: said });
  });
}

// ---- the flows ----
const INTENT = { status: "מצב הלקוח", history: "היסטוריית לקוח", period_sum: "כמה נגבה בתקופה", last_job: "העבודה האחרונה" };

export function lookupFlow(extra = {}) {
  return {
    kind: "lookup", label: "מה לברר?", example: "למשל: מה המצב אצל דנה?", ...extra,
    ask: (t) => post("/ai/lookup", { text: t }),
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

export function proposeFlow(extra = {}) {
  return {
    kind: "propose", label: "מה לומר על העבודה?", example: "למשל: דנה כהן, נזילה, אבוא מחר בעשר, מאה ועוד מע\"מ", ...extra,
    ask: (t) => post("/ai/propose-work-order", { text: t }),
    describe(task) {
      const d = task.result.data, none = "לא נאמר", rows = [row("לקוח", d.customer_name.value || none), row("טלפון", d.customer_phone.value ? bdi(d.customer_phone.value) : none),
        row("כתובת", d.address.value || none), row("בעיה", d.title.value || none)];
      if (d.diagnosis) rows.push(row("ביקור אבחון", bdi(d.diagnosis.local)), row("עלות הביקור", d.diagnosis.net_amount ? bdi(`₪${d.diagnosis.net_amount}${d.diagnosis.add_vat ? " + מע\"מ" : ""}`) : "בלי תשלום"));
      return rows;
    },
    done(task, out) {
      const d = task.result.data;
      sessionStorage.setItem("ms.open", JSON.stringify({ prefill: out.prefill, diagnosis: d.diagnosis, matches: d.customer_matches }));
      location.assign("/pages/open.html");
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
      return rows;
    },
    async done(task, out) { // PUT replaces the whole profile: what was not said stays as it is
      const cur = await api("/profile");
      await api("/profile", { method: "PUT", body: { full_name: cur.full_name, business_name: cur.business_name, phone: cur.phone, ...out.prefill } });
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

// ---- the home sentence: one box for everything; which route it goes to is decided here until the real agent (round 4) does it ----
export function routeKind(t) {
  if (/קוראים לי|שמי |השם שלי/.test(t)) return "profile";
  if (/מאחר|מאחרת|להזיז|לדחות|לשנות מועד|אאחר/.test(t)) return "reschedule";
  if (/מה המצב|היסטוריה|היסטוריית|כמה גביתי|כמה שילם|בפעם הקודמת|העבודה האחרונה|מה עשיתי|תראה לי|תראי לי|הראה לי/.test(t)) return "lookup";
  return "propose";
}

export function homeFlow(extra = {}) {
  let cur = null;
  return {
    kind: "home", label: "מה לומר?", example: "למשל: דנה כהן, נזילה, אבוא מחר בעשר. או: מה המצב אצל דנה?", ...extra,
    async ask(t) {
      const k = routeKind(t);
      if (k === "reschedule") {
        const next = (await api(`/appointments?${q({ from: new Date().toISOString() })}`)).items[0];
        if (!next) throw new Error("אין פגישה קרובה להזיז. אפשר לשנות מועד ב\"הפגישות שלי\".");
        cur = rescheduleFlow(next, extra);
      } else cur = { lookup: lookupFlow, propose: proposeFlow, profile: profileFlow }[k](extra);
      return cur.ask(t);
    },
    describe: (task) => cur.describe(task),
    candidates: (task) => cur.candidates?.(task),
    done: (task, out, pick) => cur.done(task, out, pick),
  };
}
