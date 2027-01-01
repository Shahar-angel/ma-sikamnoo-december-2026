// Demo layer: an in-browser fake of the API and of Supabase Auth. Loaded (classic script) after config.js and before the app's modules.
// The app code is the real one and is not touched: this file only answers fetch() calls to the demo API base and the demo auth URL.
// State lives in sessionStorage (one tab, gone when it closes). Data shapes follow backend/app/schemas and backend/tests/e2e_server.py.
// Everything here is fictional: names, phones (050-000-xxxx) and addresses. AI routes return fixed, realistic answers.
(() => {
  "use strict";
  const C = window.MS_CONFIG, BASE = C.base || "", API = C.apiBase, SB = C.supabaseUrl, KEY = "ms.demo.db";
  const pad = (n) => String(n).padStart(2, "0");
  const VAT = 18;

  // ---- time (Israel wall clock) ----
  const TZ = "Asia/Jerusalem";
  const ilParts = (ms) => {
    const p = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).formatToParts(new Date(ms));
    const g = (t) => +p.find((x) => x.type === t).value;
    return { y: g("year"), m: g("month"), d: g("day"), h: g("hour"), mi: g("minute") };
  };
  const ilMs = (y, m, d, h, mi) => { let g = Date.UTC(y, m - 1, d, h, mi); for (let i = 0; i < 2; i++) { const p = ilParts(g); g += Date.UTC(y, m - 1, d, h, mi) - Date.UTC(p.y, p.m - 1, p.d, p.h, p.mi); } return g; };
  const at = (dayOff, h, mi = 0) => { const t = ilParts(Date.now()); return ilMs(t.y, t.m, t.d + dayOff, h, mi); };
  const iso = (ms) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
  const isoMs = (ms) => new Date(ms).toISOString();
  const local = (ms) => { const p = ilParts(ms); return `${pad(p.d)}.${pad(p.m)}.${p.y} ${pad(p.h)}:${pad(p.mi)}`; };
  const ts = (v) => Date.parse(v);
  const DAY = 864e5;

  // ---- ids ----
  const hex = (n) => Array.from(crypto.getRandomValues(new Uint8Array(n)), (b) => b.toString(16).padStart(2, "0")).join("").slice(0, n);
  const uid = () => `${hex(8)}-${hex(4)}-4${hex(3)}-8${hex(3)}-${hex(12)}`;
  const token43 = () => btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const m2 = (n) => (Math.round(Number(n) * 100) / 100).toFixed(2);
  const hash = (o) => { const s = JSON.stringify(o); let a = 5381, b = 52711; for (let i = 0; i < s.length; i++) { a = ((a * 33) ^ s.charCodeAt(i)) >>> 0; b = ((b * 31) + s.charCodeAt(i)) >>> 0; } return (a.toString(16).padStart(8, "0") + b.toString(16).padStart(8, "0")).repeat(4); };

  // ---- seed ----
  let db = null;
  const save = () => { try { sessionStorage.setItem(KEY, JSON.stringify(db)); } catch { /* the demo keeps working from memory */ } };
  const load = () => { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; } };

  function seed() {
    const now = Date.now();
    const d = { v: 1, profile: { id: uid(), created_at: iso(now - 90 * DAY), updated_at: iso(now - 90 * DAY), full_name: "אבי מנשה", phone: "050-000-1000", business_name: "מנשה אינסטלציה", vat_mode: "add", diagnosis_enabled: true, notifications: false,
      a11y_contact_name: "אבי מנשה", a11y_contact_phone: "050-000-1000", a11y_contact_email: "a11y@example.test", news_seen_at: null },
      customers: [], wos: [], appts: [], ags: [], events: [], tasks: {}, tokens: {}, woToken: {} };
    const cust = (name, phone, address, ageDays) => { const c = { id: uid(), created_at: iso(now - ageDays * DAY), updated_at: iso(now - ageDays * DAY), full_name: name, phone, email: null, address }; d.customers.push(c); return c; };
    const wo = (c, title, status, createdMs, o = {}) => { const w = { id: uid(), created_at: iso(createdMs), updated_at: iso(createdMs), customer_id: c.id, title, description: null, address: c.address, status, opened_at: iso(createdMs + 36e5), completed_at: null, ...o }; d.wos.push(w); return w; };
    const ag = (w, items, vat, status, createdMs, est = true) => { const a = { id: uid(), work_order_id: w.id, currency: "ILS", terms: est ? "הצעת מחיר" : "תנאים", version: 1, status, created_at: iso(createdMs), items, is_estimate: est, overrun_cap: null, add_vat: vat, ...price(items, vat) }; d.ags.push(a); return a; };
    const appt = (w, kind, startMs, status, o = {}) => { const a = { id: uid(), work_order_id: w.id, kind, starts_at: iso(startMs), duration_minutes: 60, location: w.address, note: null, net_amount: null, add_vat: false, vat_rate: null, fee_total: null, status, version: 1,
      confirmed_starts_at: status === "confirmed" ? iso(startMs) : null, requested_starts_at: null, response_note: null, last_actor: "professional", created_at: iso(startMs - 3 * DAY), updated_at: iso(startMs - 3 * DAY), ...o }; d.appts.push(a); return a; };
    const ev = (w, type, desc, src, ref, vis, ms, by = "me") => { const e = { id: uid(), work_order_id: w.id, event_type: type, description: desc, source_type: src, source_reference: ref, visibility: vis, created_by: by === "me" ? d.profile.id : null, corrects_event_id: null, created_at: iso(ms) }; d.events.push(e); return e; };
    const done = (w, text, ms) => ev(w, "completion_summary", text, "professional_confirmed", null, "customer", ms);
    const opened = (w, text, ms) => ev(w, "system", text, "original", "opening", "internal", ms);
    const items = (part, labor) => [{ kind: "part", description: part[0], amount: m2(part[1]) }, { kind: "labor", description: labor[0], amount: m2(labor[1]) }];

    const dana = cust("דנה כהן", "050-000-1101", "הרצל 10, תל אביב", 200), moshe = cust("משה לוי", "050-000-1102", "בן גוריון 5, חולון", 160), noa = cust("נועה ברק", "050-000-1103", "הנרייטה סולד 7, תל אביב", 120),
      uri = cust("אורי שפירא", "050-000-1104", "הגפן 12, רמת גן", 100), ronit = cust("רונית ביטון", "050-000-1105", "אלנבי 40, תל אביב", 50), yael = cust("יעל מזרחי", "050-000-1106", "ז'בוטינסקי 3, גבעתיים", 80),
      alon = cust("אלון דהן", "050-000-1107", "הרצל 22, בני ברק", 5), tamar = cust("תמר גולן", "050-000-1108", "סוקולוב 9, הרצליה", 70);

    // finished jobs (history)
    const j1 = wo(dana, "החלפת ברז במטבח", "completed", now - 24 * DAY, { completed_at: iso(now - 21 * DAY) }); ag(j1, items(["ברז", 300], ["עבודה", 200]), true, "approved", now - 23 * DAY, false); done(j1, "הוחלף ברז במטבח, נבדק, אין נזילה.", now - 21 * DAY);
    const j2 = wo(dana, "פתיחת סתימה", "completed", now - 240 * DAY, { completed_at: iso(now - 238 * DAY) }); ag(j2, [{ kind: "labor", description: "פתיחת סתימה", amount: "350.00" }], false, "approved", now - 239 * DAY, false);
    const jt = wo(tamar, "תיקון ברז כיור", "completed", now - 60 * DAY, { completed_at: iso(now - 58 * DAY) }); ag(jt, items(["אטם וקרטוש", 80], ["עבודה", 220]), false, "approved", now - 59 * DAY, false); done(jt, "הוחלף קרטוש בברז הכיור.", now - 58 * DAY);

    // Yael: a finished job with a final bill (customer link: the bill)
    const jy = wo(yael, "התקנת מזגן עילי", "completed", now - 9 * DAY, { completed_at: iso(now - 5 * DAY) });
    ag(jy, items(["מזגן 1.5 כ\"ס", 2400], ["התקנה", 600]), true, "approved", now - 8 * DAY); done(jy, "הותקן מזגן עילי בסלון, נבדקו קירור וניקוז.", now - 5 * DAY);

    // today: three visits
    const ju = wo(uri, "החלפת דוד חשמלי", "in_progress", now - 6 * DAY); opened(ju, "דוד ישן מטפטף, צריך להחליף לדוד 50 ליטר.", now - 6 * DAY);
    const ua = ag(ju, items(["דוד חשמלי 50 ליטר", 850], ["עבודה", 330]), true, "approved", now - 5 * DAY); appt(ju, "work", at(0, 9, 0), "confirmed");
    ev(ju, "approval", `הלקוח אישר: הצעת מחיר (סכום ₪${Number(ua.total_amount).toLocaleString("he-IL",{minimumFractionDigits:2})})`, "customer_approved", "agreement v1", "customer", now - 5 * 36e5, null);
    const jn = wo(noa, "בדיקת לחץ מים נמוך", "open", now - 3 * DAY); opened(jn, "לחץ המים במקלחת חלש, צריך לבדוק.", now - 3 * DAY);
    const na = appt(jn, "diagnosis", at(0, 15, 0), "declined", { net_amount: "150.00", add_vat: true, vat_rate: "18.00", fee_total: "177.00", last_actor: "customer" });
    ev(jn, "appointment", "הלקוח לא אישר את המועד", "original", `appointment ${na.id} v2`, "customer", now - 2 * 36e5, null);
    const jm = wo(moshe, "החלפת סיפון מתחת לכיור", "in_progress", now - 4 * DAY); opened(jm, "נזילה מהסיפון, מחליפים סיפון וצינור.", now - 4 * DAY);
    ag(jm, items(["סיפון וצינור", 140], ["עבודה", 280]), false, "approved", now - 3 * DAY); appt(jm, "work", at(0, 16, 30), "confirmed");

    // Ronit: an estimate waits for her answer (the customer entry), with a visit tomorrow
    const jr = wo(ronit, "החלפת ברז באמבטיה", "open", now - 2 * DAY); opened(jr, "הברז באמבטיה לא נסגר עד הסוף, כנראה צריך להחליף.", now - 2 * DAY);
    ag(jr, items(["ברז אמבטיה", 320], ["עבודה", 180]), true, "pending", now - 1 * DAY);
    appt(jr, "work", at(1, 10, 0), "proposed");
    const T = C.demoTokens; // fixed links for the two seeded customers (the landing page links to them)
    d.tokens[T.estimate] = { wo: jr.id, exp: now + 14 * DAY }; d.woToken[jr.id] = T.estimate;
    d.tokens[T.bill] = { wo: jy.id, exp: now + 14 * DAY }; d.woToken[jy.id] = T.bill;
    return d;
  }

  // ---- the money (the app shows these strings as they are) ----
  function price(items, vat) {
    const known = items.filter((i) => i.amount !== null && i.amount !== undefined && i.amount !== "");
    const sub = known.reduce((a, i) => a + Number(i.amount), 0), v = vat ? Math.round(sub * VAT) / 100 : 0;
    return { total_amount: m2(sub + v), subtotal: m2(sub), vat_rate: vat ? m2(VAT) : null, vat_amount: vat ? m2(v) : null, has_unknown: known.length < items.length, net_amount: null };
  }
  const agOut = (a) => { const { work_order_id, ...r } = a; return r; };
  const approved = (wid) => db.ags.filter((a) => a.work_order_id === wid && a.status === "approved").sort((x, y) => ts(y.created_at) - ts(x.created_at))[0];
  function bill(wid) {
    const a = approved(wid), sum = db.events.find((e) => e.work_order_id === wid && e.event_type === "completion_summary");
    const t = a ? a.total_amount : "0.00";
    return { lines: a ? a.items.map((i) => ({ kind: i.kind, description: i.description, amount: i.amount })) : [], vat: a && a.add_vat ? { rate: a.vat_rate, amount: a.vat_amount } : null, estimate_total: a ? a.total_amount : null, changes: [], total: t, pending_total: "0.00",
      grand_total: t, vat_total: a && a.add_vat ? a.vat_amount : "0.00", vat_by_rate: a && a.add_vat ? [{ rate: a.vat_rate, amount: a.vat_amount }] : [], visit_fee: null, summary_text: sum ? sum.description : null, partial: false };
  }

  // ---- helpers over the tables ----
  const E = (status, code, message) => ({ status, body: { error: { code, message } } });
  const NOT_FOUND = E(404, "not_found", "הפריט לא נמצא");
  const UNAVAILABLE = E(503, "demo_unavailable", "בדמו לא זמין");
  const ok = (body, status = 200) => ({ status, body });
  const wo = (id) => db.wos.find((w) => w.id === id), cust = (id) => db.customers.find((c) => c.id === id);
  const woOut = (w) => { const { ...r } = w; return r; };
  const nextVisit = (wid) => db.appts.filter((a) => a.work_order_id === wid && (a.status === "proposed" || a.status === "confirmed") && ts(a.starts_at) > Date.now()).map((a) => a.starts_at).sort()[0] || null;
  const current = (cid) => db.wos.filter((w) => w.customer_id === cid && w.status !== "closed").sort((a, b) => ts(b.created_at) - ts(a.created_at))[0] || null;
  const active = (cid) => { const w = current(cid); return w ? { id: w.id, title: w.title, status: w.status, next_visit_at: nextVisit(w.id) } : null; };
  const apptOut = (a) => ({ ...a, needs_customer_approval: a.status === "proposed" });
  const addEvent = (wid, type, desc, src, ref, vis, by = "me") => { const e = { id: uid(), work_order_id: wid, event_type: type, description: desc, source_type: src, source_reference: ref, visibility: vis, created_by: by === "me" ? db.profile.id : null, corrects_event_id: null, created_at: isoMs(Date.now()) }; db.events.push(e); return e; };
  const page = (q) => ({ limit: Math.min(Math.max(+q.get("limit") || 50, 1), 200), offset: Math.max(+q.get("offset") || 0, 0) });
  const slice = (rows, q) => { const { limit, offset } = page(q); return { items: rows.slice(offset, offset + limit), limit, offset }; };
  const body422 = E(422, "validation_error", "הנתונים שנשלחו אינם תקינים");
  const PHONE_RE = /^\+?[0-9][0-9 ()-]{5,29}$/;

  // ---- the fixed "AI" ----
  const HOURS = { אחת: 13, שתיים: 14, שתים: 14, שלוש: 15, ארבע: 16, חמש: 17, שש: 18, שבע: 19, שמונה: 8, תשע: 9, עשר: 10, "אחת עשרה": 11, "שתים עשרה": 12 };
  function whenOf(text) {
    const day = /מחרתיים/.test(text) ? 2 : /מחר/.test(text) ? 1 : /היום/.test(text) ? 0 : null;
    if (day === null) return null;
    let h = 10, mi = 0;
    const num = /ב(?:שעה )?(\d{1,2})(?::(\d{2}))?/.exec(text);
    if (num) { h = +num[1]; mi = +(num[2] || 0); } else for (const [w, v] of Object.entries(HOURS).sort((a, b) => b[0].length - a[0].length)) if (new RegExp(`ב${w}(?![\\u0590-\\u05ff])`).test(text)) { h = v; break; }
    if (h > 23 || mi > 59) return null;
    const ms = at(day, h, mi);
    return { ms, date: (() => { const p = ilParts(ms); return `${p.y}-${pad(p.m)}-${pad(p.d)}`; })(), time: `${pad(h)}:${pad(mi)}` };
  }
  function proposeWork(text) {
    const segs = text.split(/[,،\n]/).map((s) => s.trim()).filter(Boolean);
    const first = segs[0] || "", name = first && first.split(/\s+/).length <= 3 && !/\d/.test(first) ? first : "";
    const rest = name ? segs.slice(1) : segs, title = (rest[0] || text).replace(/\s+/g, " ").slice(0, 120);
    const items = [];
    for (const m of text.matchAll(/([֐-׿'"]+)\s+(\d{2,6})(?!\d|:)/g)) {
      if (/^(ב|מחר|היום|עד|בשעה)/.test(m[1]) && !/^(ברז|בורג|בוילר)/.test(m[1])) continue;
      items.push({ kind: /^עבוד/.test(m[1]) ? "labor" : "part", description: m[1], amount: m2(m[2]), source: "ai_extracted" });
    }
    const w = whenOf(text), n = name.replace(/\s+/g, " ").trim().toLowerCase();
    const matches = n ? db.customers.filter((c) => c.full_name.toLowerCase().includes(n) || n.includes(c.full_name.toLowerCase())).slice(0, 5).map((c) => ({ id: c.id, full_name: c.full_name, address: c.address, source: "ai_inference" })) : [];
    const sure = /ועוד מע"?מ|\+ ?מע"?מ|כולל מע"?מ/.test(text);
    return { title: { value: title, source: "ai_extracted" }, description: { value: text, source: "original" }, address: { value: null, source: "ai_extracted" }, customer_name: { value: name || null, source: "ai_extracted" },
      customer_phone: { value: (/0\d{1,2}[- ]?\d{3}[- ]?\d{4}/.exec(text) || [null])[0], source: "ai_extracted" }, amounts_mentioned: [], diagnosis: null,
      work: w ? { kind: "work", starts_at: iso(w.ms), local: local(w.ms), source: "ai_extracted" } : null, visit_kind: null, items, add_vat: db.profile.vat_mode !== "exempt", add_vat_source: sure ? "original" : "ai_inference",
      customer_matches: matches, question: null, internal_note: null, unsure_note: null, engine: "ai", ai_fallback: false };
  }
  const task = (type, wid, data, status = "completed") => { const t = { id: uid(), task_type: type, work_order_id: wid, status, confidence: 0.9, result: { engine: "ai", question: null, data }, created_at: isoMs(Date.now()), prefill: null }; db.tasks[t.id] = t; save(); return t; };
  const prefillOf = (d) => ({ title: d.title.value, description: d.description.value, address: d.address.value, customer_name: d.customer_name.value, customer_phone: d.customer_phone.value,
    items: d.items.map(({ kind, description, amount }) => ({ kind, description, amount })), add_vat: d.add_vat, add_vat_source: d.add_vat_source });

  // ---- auth (Supabase REST) ----
  const session = (email) => { const exp = Math.floor(Date.now() / 1000) + 3600; return { access_token: "demo." + hex(24), token_type: "bearer", expires_in: 3600, expires_at: exp, refresh_token: "demo-refresh-" + hex(12), user: { id: db.profile.id, email: email || "demo@example.test" } }; };
  function auth(path, init) {
    let b = {}; try { b = JSON.parse(init.body || "{}"); } catch { /* none */ }
    const route = path.split("?")[0];
    if (route === "token") {
      if ((path.includes("grant_type=password")) && !(String(b.email || "").includes("@") && b.password)) return { status: 400, body: { code: 400, error_code: "invalid_credentials", msg: "x" } };
      return ok(session(b.email)); // the demo accepts any e-mail and password
    }
    if (route === "logout" || route === "recover") return ok({});
    if (route === "user") return ok({ id: db.profile.id });
    return { status: 400, body: { code: 400, error_code: "validation_failed", msg: "x" } };
  }

  // ---- routes ----
  const routes = [];
  const R = (method, re, fn) => routes.push([method, new RegExp("^" + re + "$"), fn]);
  const ID = "([0-9a-f-]{36})";

  const profOut = () => { const { news_seen_at, ...p } = db.profile; return p; };
  R("GET", "/profile", () => ok(profOut()));
  R("PUT", "/profile", (_m, b) => {
    if (!b || !String(b.full_name || "").trim()) return body422;
    Object.assign(db.profile, { full_name: b.full_name, business_name: b.business_name ?? null, phone: b.phone ?? null, a11y_contact_name: b.a11y_contact_name ?? null, a11y_contact_phone: b.a11y_contact_phone ?? null,
      a11y_contact_email: b.a11y_contact_email ?? null, website: "website" in b ? b.website : db.profile.website ?? null, owner_email: "owner_email" in b ? b.owner_email : db.profile.owner_email ?? null, vat_mode: b.vat_mode || db.profile.vat_mode, diagnosis_enabled: b.diagnosis_enabled !== false, notifications: b.notifications ?? db.profile.notifications ?? false, updated_at: isoMs(Date.now()) });
    return ok(profOut());
  });
  R("GET", "/terms", () => ok({ version: "2026-12-13", accepted: true, accepted_at: iso(Date.now() - 60 * DAY) }));
  R("POST", "/terms", () => ok({ version: "2026-12-13", accepted: true, accepted_at: iso(Date.now()) }, 201));
  R("GET", "/calendar/google", () => ok({ configured: false, connected: false, status: null, connected_at: null, last_error: null }));

  // customers
  // the customers board: a small version of services/nextstep.py, enough for the seeded story
  R("GET", "/customers/board", () => {
    const LABEL = { visit: "קביעת מועד", estimate: "שליחת הצעת מחיר", resend: "שליחה שוב", fix: "תיקון ושליחה שוב", start: "התחלת העבודה", finish: "סיום העבודה", new_job: "עבודה חדשה" };
    const when = (a) => { const d = new Date(a.starts_at), n = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / DAY); return `${n === 0 ? "היום" : n === 1 ? "מחר" : `ב-${d.getDate()}.${d.getMonth() + 1}`} ב-${d.toTimeString().slice(0, 5)}`; };
    const items = db.customers.map((c) => {
      const w = db.wos.filter((x) => x.customer_id === c.id && x.status !== "closed").sort((a, b) => ts(b.created_at) - ts(a.created_at))[0];
      const out = (group, tone, line, key, more = {}) => ({ id: c.id, full_name: c.full_name, phone: c.phone, address: c.address, title: w ? w.title : null, group, tone, line, action: { key, label: LABEL[key] }, ids: { customer_id: c.id, ...(w ? { work_order_id: w.id } : {}), ...more } });
      if (!w) return out("done", "hold", "אין עבודה פתוחה", "new_job");
      if (w.status === "completed") return out("done", "ok", "העבודה הסתיימה", "new_job");
      const appts = db.appts.filter((a) => a.work_order_id === w.id && a.status !== "cancelled").sort((a, b) => ts(a.starts_at) - ts(b.starts_at));
      const ag = db.ags.filter((a) => a.work_order_id === w.id).sort((a, b) => ts(b.created_at) - ts(a.created_at))[0];
      const no = appts.find((a) => a.status === "declined"), ask = appts.find((a) => a.status === "proposed"), sure = appts.find((a) => a.status === "confirmed");
      if (w.status !== "in_progress" && (no || ag?.status === "rejected")) return out("mine", "act", "לא אישר/ה", "fix", no ? { appointment_id: no.id } : { record_id: ag.id });
      if (ag?.status === "pending") return out("customer", "hold", "ההצעה נשלחה, אין תשובה", "resend", { record_id: ag.id });
      if (ask) return out("customer", "hold", "המועד נשלח, אין תשובה", "resend", { appointment_id: ask.id });
      if (w.status === "in_progress") return out("work", "ok", "העבודה בביצוע", "finish");
      if (sure) return out("work", "ok", `ביקור ${when(sure)}`, sure.kind === "diagnosis" ? "estimate" : "start", { appointment_id: sure.id });
      if (ag?.status === "approved") return out("mine", "act", "ההצעה אושרה, אין מועד לעבודה", "visit");
      return out("mine", "act", "אין מועד לאבחון", "visit");
    });
    return ok({ groups: [{ key: "mine", label: "מחכה לכם" }, { key: "customer", label: "מחכה ללקוח" }, { key: "work", label: "בעבודה" }, { key: "done", label: "הסתיים" }], items });
  });
  R("GET", "/customers", (_m, _b, q) => {
    const term = q.get("q");
    if (term !== null) {
      const t = term.trim().toLowerCase(), digits = t.replace(/[^0-9]/g, "");
      if (t.length < 2 || t.length > 60) return body422;
      const hits = db.customers.filter((c) => c.full_name.toLowerCase().includes(t) || c.address.toLowerCase().includes(t) || (digits.length >= 3 && c.phone.replace(/[^0-9]/g, "").includes(digits)))
        .sort((a, b) => (active(b.id) ? 1 : 0) - (active(a.id) ? 1 : 0)).slice(0, 10).map((c) => ({ id: c.id, full_name: c.full_name, phone: c.phone, address: c.address, active_work_order: active(c.id) }));
      return ok({ items: hits, limit: 10, offset: 0 });
    }
    const rows = [...db.customers].sort((a, b) => ts(b.created_at) - ts(a.created_at)).map((c) => ({ ...c, active_work_order: active(c.id) }));
    return ok(slice(rows, q));
  });
  R("POST", "/customers", (_m, b) => {
    const name = String(b?.full_name || "").trim(), phone = String(b?.phone || "").trim(), address = String(b?.address || "").trim();
    if (!name || !address || !PHONE_RE.test(phone)) return body422;
    const c = { id: uid(), created_at: isoMs(Date.now()), updated_at: isoMs(Date.now()), full_name: name, phone, email: null, address };
    db.customers.push(c); return ok(c, 201);
  });
  R("GET", `/customers/${ID}`, (m) => { const c = cust(m[1]); return c ? ok(c) : NOT_FOUND; });
  R("PATCH", `/customers/${ID}`, (m, b) => { const c = cust(m[1]); if (!c) return NOT_FOUND; if ("email" in (b || {})) c.email = b.email; return ok(c); });
  R("GET", `/customers/${ID}/summary`, (m) => {
    const c = cust(m[1]); if (!c) return NOT_FOUND;
    const jobs = db.wos.filter((w) => w.customer_id === c.id), cur = current(c.id);
    const out = { customer: { full_name: c.full_name, phone: c.phone, email: c.email, address: c.address }, current_work: null, previous_count: jobs.length - (cur ? 1 : 0) };
    if (!cur) return ok(out);
    const pending = [];
    if (db.ags.some((a) => a.work_order_id === cur.id && a.status === "pending")) pending.push("awaiting_customer");
    const fut = db.appts.filter((a) => a.work_order_id === cur.id && (a.status === "proposed" || a.status === "confirmed") && ts(a.starts_at) > Date.now()).sort((a, b) => ts(a.starts_at) - ts(b.starts_at));
    if (fut.some((a) => a.status === "proposed")) pending.push("appointment_awaiting_answer");
    const n = fut[0];
    out.current_work = { id: cur.id, title: cur.title, status: cur.status, pending, next_appointment: n ? { id: n.id, starts_at: n.starts_at, kind: n.kind, status: n.status } : null, agreed_total: bill(cur.id).total, pending_total: "0.00", additions: [] };
    return ok(out);
  });
  R("GET", `/customers/${ID}/history`, (m, _b, q) => {
    const c = cust(m[1]); if (!c) return NOT_FOUND;
    const from = q.get("from"), to = q.get("to"), when = (w) => ts(w.completed_at || w.opened_at || w.created_at);
    let jobs = db.wos.filter((w) => w.customer_id === c.id).sort((a, b) => when(b) - when(a));
    if (from && to) jobs = jobs.filter((w) => when(w) >= ts(from) && when(w) < ts(to));
    const { limit, offset } = page(q), sum = jobs.reduce((a, w) => a + Number(bill(w.id).total), 0);
    const items = jobs.slice(offset, offset + limit).map((w) => ({ work_order_id: w.id, title: w.title, status: w.status, opened_at: w.opened_at, completed_at: w.completed_at, agreed_total: bill(w.id).total, visit_fee: null, summary_text: bill(w.id).summary_text, changes_count: 0 }));
    return ok({ customer: { full_name: c.full_name, phone: c.phone, email: c.email, address: c.address }, items, limit, offset, totals: { jobs: jobs.length, agreed_total_sum: m2(sum), visit_fees_sum: "0.00" } });
  });

  // work orders
  R("POST", "/work-orders", (_m, b) => {
    if (!b || !cust(b.customer_id) || !String(b.title || "").trim()) return body422;
    const c = cust(b.customer_id), w = { id: uid(), created_at: isoMs(Date.now()), updated_at: isoMs(Date.now()), customer_id: c.id, title: String(b.title).trim(), description: b.description || null, address: b.address || c.address, status: "draft", opened_at: null, completed_at: null };
    db.wos.push(w); return ok(woOut(w), 201);
  });
  R("GET", `/work-orders/${ID}`, (m) => { const w = wo(m[1]); return w ? ok(woOut(w)) : NOT_FOUND; });
  R("PATCH", `/work-orders/${ID}`, (m, b) => {
    const w = wo(m[1]); if (!w) return NOT_FOUND;
    if (!["open", "in_progress"].includes(b?.status)) return UNAVAILABLE;
    w.status = b.status; w.updated_at = isoMs(Date.now()); if (b.status === "open" && !w.opened_at) w.opened_at = w.updated_at;
    return ok(woOut(w));
  });
  R("GET", `/work-orders/${ID}/summary`, (m) => (wo(m[1]) ? ok({ agreed_total: bill(m[1]).total, pending_total: "0.00", permissions: [] }) : NOT_FOUND));
  R("GET", `/work-orders/${ID}/bill`, (m) => (wo(m[1]) ? ok(bill(m[1])) : NOT_FOUND));
  R("GET", `/work-orders/${ID}/(?:updates|permissions|changes)`, (m, _b, q) => (wo(m[1]) ? ok({ items: [], ...page(q) }) : NOT_FOUND));
  R("GET", `/work-orders/${ID}/events`, (m, _b, q) => (wo(m[1]) ? ok(slice(db.events.filter((e) => e.work_order_id === m[1]).sort((a, b) => ts(a.created_at) - ts(b.created_at)).map(({ work_order_id, ...e }) => e), q)) : NOT_FOUND));
  R("POST", `/work-orders/${ID}/events`, (m, b) => {
    if (!wo(m[1])) return NOT_FOUND;
    if (!b || !String(b.description || "").trim()) return body422;
    const { work_order_id, ...e } = addEvent(m[1], b.event_type || "system", String(b.description).trim(), b.source_type || "original", b.source_reference || null, b.visibility || "customer");
    return ok(e, 201);
  });
  R("GET", `/work-orders/${ID}/appointments`, (m, _b, q) => (wo(m[1]) ? ok(slice(db.appts.filter((a) => a.work_order_id === m[1]).sort((a, b) => ts(a.starts_at) - ts(b.starts_at)).map(apptOut), q)) : NOT_FOUND));
  R("POST", `/work-orders/${ID}/appointments`, (m, b) => {
    const w = wo(m[1]); if (!w) return NOT_FOUND;
    if (!b || !["work", "diagnosis"].includes(b.kind) || !(ts(b.starts_at) > Date.now())) return E(422, "validation_error", "המועד חייב להיות בעתיד");
    if (b.kind === "diagnosis" && db.profile.diagnosis_enabled === false) return E(422, "diagnosis_disabled", "ביקורי אבחון כבויים בפרופיל. אפשר לקבוע ביקור לעבודה");
    const net = b.kind === "diagnosis" && b.net_amount ? Number(b.net_amount) : null, vat = !!(net && b.add_vat);
    const a = { id: uid(), work_order_id: w.id, kind: b.kind, starts_at: iso(ts(b.starts_at)), duration_minutes: b.duration_minutes || 60, location: w.address, note: b.note || null, net_amount: net ? m2(net) : null, add_vat: vat, vat_rate: vat ? m2(VAT) : null,
      fee_total: net ? m2(net * (vat ? 1 + VAT / 100 : 1)) : null, status: "proposed", version: 1, confirmed_starts_at: null, requested_starts_at: null, response_note: null, last_actor: "professional", created_at: isoMs(Date.now()), updated_at: isoMs(Date.now()) };
    db.appts.push(a);
    addEvent(w.id, "appointment", `נקבע ביקור ${b.kind === "diagnosis" ? "אבחון" : "לעבודה"} ל-${local(ts(a.starts_at))} (ממתין לאישור הלקוח)`, "professional_confirmed", `appointment ${a.id} v1`, "customer", null);
    return ok(apptOut(a), 201);
  });
  R("GET", `/work-orders/${ID}/agreements`, (m, _b, q) => (wo(m[1]) ? ok(slice(db.ags.filter((a) => a.work_order_id === m[1]).sort((x, y) => ts(y.created_at) - ts(x.created_at)).map(agOut), q)) : NOT_FOUND));
  R("POST", `/work-orders/${ID}/agreements`, (m, b) => {
    if (!wo(m[1])) return NOT_FOUND;
    const items = (b?.items || []).map((i) => ({ kind: i.kind, description: String(i.description || "").trim(), amount: i.amount === null || i.amount === undefined || i.amount === "" ? null : m2(i.amount) }));
    if (!items.length || items.some((i) => !i.description || !["part", "labor", "other"].includes(i.kind))) return body422;
    const a = { id: uid(), work_order_id: m[1], currency: "ILS", terms: b.terms || "הצעת מחיר", version: 1, status: "draft", created_at: isoMs(Date.now()), items, is_estimate: !!b.is_estimate, overrun_cap: b.overrun_cap ? m2(b.overrun_cap) : null, add_vat: !!b.add_vat, ...price(items, !!b.add_vat) };
    db.ags.push(a); return ok(agOut(a), 201);
  });
  R("POST", `/agreements/${ID}/submit`, (m, b) => {
    const a = db.ags.find((x) => x.id === m[1]); if (!a) return NOT_FOUND;
    if (a.status !== "draft" || (b && b.version !== a.version)) return E(409, "stale_version", "הבקשה עודכנה");
    a.status = "pending"; return ok(agOut(a));
  });
  R("POST", `/agreements/${ID}/withdraw`, (m) => { const a = db.ags.find((x) => x.id === m[1]); if (!a) return NOT_FOUND; a.status = "cancelled"; return ok(agOut(a)); });
  R("POST", `/work-orders/${ID}/complete`, (m) => {
    const w = wo(m[1]); if (!w) return NOT_FOUND;
    if (db.ags.some((a) => a.work_order_id === w.id && a.status === "pending")) return E(409, "pending_requests", "יש בקשות הממתינות להחלטת הלקוח");
    w.status = "completed"; w.completed_at = isoMs(Date.now()); w.updated_at = w.completed_at; return ok(woOut(w));
  });
  R("POST", `/work-orders/${ID}/completion-summary`, (m, b) => {
    if (!wo(m[1])) return NOT_FOUND;
    if (!String(b?.text || "").trim()) return body422;
    const { work_order_id, ...e } = addEvent(m[1], "completion_summary", String(b.text).trim(), "professional_confirmed", null, "customer"); return ok(e, 201);
  });
  R("POST", `/work-orders/${ID}/portal-link`, (m) => {
    const w = wo(m[1]); if (!w) return NOT_FOUND;
    let t = db.woToken[w.id];
    if (!t) { t = token43(); db.woToken[w.id] = t; }
    const exp = Date.now() + 14 * DAY; db.tokens[t] = { wo: w.id, exp };
    return ok({ url: `${location.origin}${BASE}/pages/portal.html#${t}`, expires_at: isoMs(exp) }, 201);
  });

  // appointments
  R("GET", "/appointments", (_m, _b, q) => {
    const lo = ts(q.get("from")), hi = q.get("to") ? ts(q.get("to")) : lo + 31 * DAY;
    if (isNaN(lo) || isNaN(hi) || hi <= lo) return E(422, "invalid_range", "טווח התאריכים אינו תקין (עם אזור זמן, עד 92 יום)");
    const rows = db.appts.filter((a) => a.status !== "cancelled" && ts(a.starts_at) >= lo && ts(a.starts_at) < hi).sort((a, b) => ts(a.starts_at) - ts(b.starts_at)).map((a) => {
      const w = wo(a.work_order_id), c = cust(w.customer_id), ag = db.ags.filter((g) => g.work_order_id === w.id).sort((x, y) => ts(y.created_at) - ts(x.created_at))[0];
      const estimate = ["approved", "pending", "rejected"].includes(ag?.status) ? ag.status : a.kind === "diagnosis" ? "after_diagnosis" : null;
      return { ...apptOut(a), estimate, work_order_title: w.title, customer_id: c.id, customer_name: c.full_name, customer_phone: c.phone };
    });
    return ok(slice(rows, q));
  });
  R("GET", `/appointments/${ID}/reminders`, (m) => { const a = db.appts.find((x) => x.id === m[1]); if (!a) return NOT_FOUND; return ok({ prefs: { day_before: true, hours_before: 3 }, items: [], limit: 50, offset: 0,
    copy_text: `מה סיכמנו: שלום, כאן ${db.profile.full_name} מ${db.profile.business_name}. תזכורת: ביקור ב-${local(ts(a.starts_at))}.\nטלפון: ${db.profile.phone}` }); });
  R("POST", `/appointments/${ID}/reschedule`, (m, b) => {
    const a = db.appts.find((x) => x.id === m[1]); if (!a) return NOT_FOUND;
    if (b.version !== a.version) return E(409, "stale_version", "הפגישה עודכנה. רעננו ונסו שוב");
    if (!(ts(b.starts_at) > Date.now())) return E(422, "validation_error", "המועד חייב להיות בעתיד");
    Object.assign(a, { starts_at: iso(ts(b.starts_at)), status: "proposed", confirmed_starts_at: null, requested_starts_at: null, version: a.version + 1, last_actor: "professional", updated_at: isoMs(Date.now()) });
    return ok(apptOut(a));
  });
  R("POST", `/appointments/${ID}/cancel`, (m, b) => { const a = db.appts.find((x) => x.id === m[1]); if (!a) return NOT_FOUND; if (b.version !== a.version) return E(409, "stale_version", "הפגישה עודכנה. רעננו ונסו שוב"); a.status = "cancelled"; a.version++; return ok(apptOut(a)); });

  // news: what customers decided (customer-authored events), since the professional last marked it seen
  const NEEDS = /^(הלקוח דחה|הלקוח לא אישר)/;
  R("GET", "/customer-news", () => {
    const seen = db.profile.news_seen_at ? ts(db.profile.news_seen_at) : 0, opened = db.newsSeen || (db.newsSeen = []);
    const items = db.events.filter((e) => e.created_by === null && ["approval", "appointment", "customer_communication"].includes(e.event_type) && ["original", "customer_approved"].includes(e.source_type)).sort((a, b) => ts(b.created_at) - ts(a.created_at))
      .map((e) => { const w = wo(e.work_order_id), c = cust(w.customer_id), needs = NEEDS.test(e.description), m = /^appointment (\S+) v(\d+)$/.exec(e.source_reference || "");
        const a = m && db.appts.find((x) => x.id === m[1]), done = needs && (!!w.completed_at || w.status === "closed" || (!!m && (!a || a.version > +m[2])));
        return { id: e.id, created_at: e.created_at, text: e.description, work_order_id: w.id, customer_id: c.id, customer_name: c.full_name, kind: e.source_reference === "feedback" ? "feedback" : "answer", needs_action: needs && !done, handled: !!done,
          keep: (ts(e.created_at) > seen && !opened.includes(e.id)) || (needs && !done) }; })
      .filter((i) => i.keep).filter((i, n, all) => i.kind === "feedback" || all.findIndex((j) => j.work_order_id === i.work_order_id && j.created_at === i.created_at) === n).slice(0, 20).map(({ keep, ...i }) => i);
    return ok({ items });
  });
  R("POST", "/customer-news/seen", (_m, b) => { const up = Math.min(ts(b.up_to), Date.now()); if (isNaN(up)) return body422; db.profile.news_seen_at = isoMs(up); return ok({ seen_at: db.profile.news_seen_at }); });
  R("POST", `/customer-news/${ID}/seen`, (m) => { if (!db.events.some((e) => e.id === m[1])) return NOT_FOUND; (db.newsSeen || (db.newsSeen = [])).includes(m[1]) || db.newsSeen.push(m[1]); return ok({ seen: true }); });
  R("GET", "/push/config", () => ok({ enabled: false, public_key: null })); // the demo has no push service: the switch explains it

  // the "AI": fixed, realistic answers
  R("POST", "/ai/propose-work-order", (_m, b) => { const t = String(b?.text || "").trim(); if (!t) return body422; return ok(task("propose_work_order", null, proposeWork(t)), 201); });
  R("POST", `/ai/tasks/${ID}/confirm`, (m) => {
    const t = db.tasks[m[1]]; if (!t) return NOT_FOUND;
    if (t.status !== "completed") return E(409, "invalid_state", "הבקשה כבר טופלה");
    t.status = "confirmed"; t.prefill = t.task_type === "propose_work_order" ? prefillOf(t.result.data) : null; return ok(t);
  });
  R("POST", `/ai/tasks/${ID}/dismiss`, (m) => { const t = db.tasks[m[1]]; if (!t) return NOT_FOUND; t.status = "dismissed"; return ok(t); });
  R("POST", "/ai/field-text", (_m, b) => {
    const text = String(b?.text || "");
    if (b?.kind === "datetime") { const w = whenOf(text); return ok({ value: null, date: w ? w.date : null, time: w ? w.time : null }); }
    if (b?.kind === "email") { const v = text.toLowerCase().replace(/\s+at\s+/g, "@").replace(/\s+dot\s+/g, ".").replace(/\s+/g, ""); return ok({ value: /^[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/.test(v) ? v : "", date: null, time: null }); }
    if (b?.kind === "profile" || b?.kind === "person") { // the demo's stand-in for the profile rules: the digits are the phone, the first words are the name
      const ph = (text.match(/0\d{1,2}-?\d{7}/) || [""])[0], parts = text.replace(ph, "").split(/[,.]/).map((x) => x.replace(/^(קוראים לי|שמי)\s+/, "").trim()).filter(Boolean), f = {};
      if (parts[0]) f[b.kind === "person" ? "name" : "full_name"] = parts[0];
      if (b.kind === "profile" && parts[1]) f.business_name = parts[1];
      if (ph) f.phone = ph.length === 10 ? `${ph.slice(0, 3)}-${ph.slice(3)}` : ph;
      return ok({ value: text, date: null, time: null, fields: f });
    }
    return ok({ value: b?.kind === "amount" ? (text.match(/\d+(?:\.\d+)?/) || [text])[0] : text, date: null, time: null });
  });
  R("POST", `/work-orders/${ID}/ai/completion`, (m, b) => {
    if (!wo(m[1])) return NOT_FOUND;
    const lines = String(b?.text || "").split(/[,.\n]+/).map((s) => s.trim()).filter(Boolean);
    if (!lines.length) return body422;
    return ok(task("completion", m[1], { lines, text: lines.join("\n"), source: "ai_extracted" }), 201);
  });

  // the customer's page (the link is the key)
  const view = (a) => hash({ id: a.id, v: a.version, s: a.status, t: a.total_amount, i: a.items });
  const apptView = (a) => hash({ id: a.id, v: a.version, s: a.status, t: a.starts_at });
  function portalCtx(h) {
    const t = db.tokens[h["x-portal-token"] || ""];
    if (!t || t.exp < Date.now() || !wo(t.wo)) return null;
    const w = wo(t.wo); return { t, w, c: cust(w.customer_id) };
  }
  // the one request: everything that waits on the job (the demo has visits and estimates only)
  function waiting(w) {
    const open = w.status !== "completed" && w.status !== "closed";
    const visits = open ? db.appts.filter((a) => a.work_order_id === w.id && a.status === "proposed").sort((a, b) => ts(a.starts_at) - ts(b.starts_at)) : [];
    const ags = db.ags.filter((a) => a.work_order_id === w.id && a.status === "pending").sort((a, b) => a.version - b.version).slice(-1);
    const parts = [...visits.map((a) => ({ type: "appointment", id: a.id, version: a.version })), ...ags.map((a) => ({ type: "agreement", id: a.id, version: a.version }))];
    return parts.length ? { visits, ags, parts, hash: hash([visits.map(apptView), ags.map(view)]), expired: visits.some((a) => ts(a.starts_at) <= Date.now()),
      estimate_after_diagnosis: visits.some((a) => a.kind === "diagnosis") && !db.ags.some((a) => a.work_order_id === w.id && ["pending", "approved"].includes(a.status)) } : null;
  }
  R("GET", `/work-orders/${ID}/request`, (m) => {
    const w = wo(m[1]); if (!w) return NOT_FOUND;
    const r = waiting(w);
    return ok({ parts: r ? [...r.visits.map((a) => ({ type: "appointment", ...apptOut(a), fee: a.fee_total ? { net_amount: a.net_amount, vat_rate: a.vat_rate, total: a.fee_total } : null })), ...r.ags.map((a) => ({ type: "agreement", ...agOut(a) }))] : [],
      expired: !!r && r.expired, estimate_after_diagnosis: !!r && r.estimate_after_diagnosis, agreed_total: bill(w.id).total });
  });
  R("GET", "/portal", (_m, _b, _q, h) => {
    const x = portalCtx(h); if (!x) return NOT_FOUND;
    const { w, c, t } = x, p = db.profile, open = w.status !== "completed" && w.status !== "closed", fb = db.events.find((e) => e.work_order_id === w.id && e.source_reference === "feedback");
    const appts = db.appts.filter((a) => a.work_order_id === w.id).sort((a, b) => ts(a.starts_at) - ts(b.starts_at)).map((a) => {
      const actions = open && ts(a.starts_at) > Date.now() ? ({ proposed: ["confirm", "decline"] })[a.status] || [] : []; // one answer per version: an answered visit is information only
      return { id: a.id, kind: a.kind, starts_at: a.starts_at, duration_minutes: a.duration_minutes, location: a.location, note: a.note, fee: a.fee_total ? { net_amount: a.net_amount, vat_rate: a.vat_rate, total: a.fee_total } : null, version: a.version, status: a.status,
        requested_starts_at: a.requested_starts_at, response_note: a.response_note, awaiting_response: actions.length > 0, actions, ...(actions.length ? { view_hash: apptView(a) } : {}) };
    });
    const ags = db.ags.filter((a) => a.work_order_id === w.id && ["pending", "approved", "rejected"].includes(a.status)).sort((a, b) => ts(a.created_at) - ts(b.created_at)).map((a, i, all) => { const o = agOut(a), pending = a.status === "pending", revised = all.slice(0, i).some((y) => y.status === "rejected");
      return { id: o.id, terms: o.terms, total_amount: o.total_amount, currency: o.currency, version: o.version, items: o.items, net_amount: o.net_amount, add_vat: o.add_vat, subtotal: o.subtotal, vat_rate: o.vat_rate, vat_amount: o.vat_amount, is_estimate: o.is_estimate,
        has_unknown: o.has_unknown, overrun_cap: o.overrun_cap, status: o.status, revised, awaiting_decision: pending, ...(pending ? { view_hash: view(a) } : {}) }; });
    const events = db.events.filter((e) => e.work_order_id === w.id && e.visibility === "customer").sort((a, b) => ts(a.created_at) - ts(b.created_at)).map((e) => ({ event_type: e.event_type, description: e.description, created_at: e.created_at, author: e.created_by ? "professional" : "system" }));
    const r = waiting(w);
    return ok({ request: r && { parts: r.parts, hash: r.hash, expired: r.expired, estimate_after_diagnosis: r.estimate_after_diagnosis }, work_order: { title: w.title, address: w.address, in_progress: w.status === "in_progress" }, customer: { full_name: c.full_name, address: c.address }, has_email: !!c.email, agreed_total: bill(w.id).total, expires_at: isoMs(t.exp),
      professional: { business_name: p.business_name, full_name: p.full_name, phone: p.phone, website: p.website ?? null, a11y_contact_name: p.a11y_contact_name, a11y_contact_phone: p.a11y_contact_phone, a11y_contact_email: p.a11y_contact_email },
      appointments: appts, overrun: null, updates: [], bill: bill(w.id), agreements: ags, permissions: [], changes: [], events, attachments: [],
      feedback: fb ? { text: fb.description.replace(/^משוב הלקוח: /, ""), created_at: fb.created_at } : null, can_feedback: !open && !fb });
  });
  // the customer's side of the app: a saved job gets its own (made-up) token; no notifications in the demo
  const saved = (h) => { const x = portalCtx(h); return x && x.t.app ? x : null; };
  R("POST", "/portal/app", (_m, _b, _q, h) => {
    const x = portalCtx(h); if (!x || x.t.app) return NOT_FOUND;
    const token = token43(), id = uid();
    db.tokens[token] = { wo: x.w.id, exp: Date.now() + 30 * DAY, app: id };
    return ok({ token, id, job: x.w.id, expires_at: isoMs(db.tokens[token].exp) }, 201);
  });
  R("GET", "/portal/app", (_m, _b, _q, h) => {
    const x = saved(h); if (!x) return NOT_FOUND;
    const done = x.w.status === "completed" || x.w.status === "closed", r = waiting(x.w);
    const visit = db.appts.filter((a) => a.work_order_id === x.w.id && a.status === "confirmed" && ts(a.starts_at) > Date.now()).sort((a, b) => ts(a.starts_at) - ts(b.starts_at))[0];
    const state = done ? "finished" : r && !r.expired ? "waiting" : x.w.status === "in_progress" ? "work" : visit ? "visit" : "open";
    return ok({ job: x.w.id, business: db.profile.business_name || db.profile.full_name, title: x.w.title, state, visit_at: state === "visit" ? visit.starts_at : null, asks: state === "waiting" ? [...new Set(r.parts.map((p) => p.type))] : [] });
  });
  R("POST", "/portal/app/remove", (_m, _b, _q, h) => { if (!saved(h)) return NOT_FOUND; delete db.tokens[h["x-portal-token"]]; return ok({ removed: true }); });
  R("GET", "/portal/push", (_m, _b, _q, h) => (saved(h) ? ok({ enabled: false, public_key: null }) : NOT_FOUND));
  R("POST", "/portal/answer", (_m, b, _q, h) => {
    const x = portalCtx(h); if (!x) return NOT_FOUND;
    const r = waiting(x.w);
    if (!r || r.hash !== b?.hash || r.expired || !["approved", "rejected"].includes(b.decision)) return E(409, "view_changed", "התוכן השתנה. רעננו את הדף");
    const yes = b.decision === "approved", stamp = isoMs(Date.now()); // one answer: its events carry one time
    for (const a of r.ags) {
      a.status = yes ? "approved" : "rejected";
      addEvent(x.w.id, "approval", `${yes ? "הלקוח אישר" : "הלקוח דחה"}: ${a.terms} (סכום ₪${Number(a.total_amount).toLocaleString("he-IL",{minimumFractionDigits:2})})`, "customer_approved", `agreement v${a.version}`, "customer", null).created_at = stamp;
    }
    for (const a of r.visits) {
      const kind = a.kind === "diagnosis" ? "ביקור האבחון" : "הביקור לעבודה";
      a.status = yes ? "confirmed" : "declined"; if (yes) a.confirmed_starts_at = a.starts_at;
      addEvent(x.w.id, "appointment", `${yes ? "הלקוח אישר" : "הלקוח דחה"}: ${kind} ב-${local(ts(a.starts_at))}`, yes ? "customer_approved" : "original", `appointment ${a.id} v${a.version + 1}`, "customer", null).created_at = stamp;
      a.version++; a.last_actor = "customer";
    }
    return ok({ decision: b.decision, recorded: true });
  });
  R("POST", "/portal/feedback", (_m, b, _q, h) => {
    const x = portalCtx(h); if (!x) return NOT_FOUND;
    const text = String(b?.text || "").trim();
    if (!text || text.length > 1000) return body422;
    if (x.w.status !== "completed" && x.w.status !== "closed") return E(409, "not_finished", "העבודה עוד לא הסתיימה");
    if (db.events.some((e) => e.work_order_id === x.w.id && e.source_reference === "feedback")) return E(409, "already_sent", "כבר נשלח משוב");
    addEvent(x.w.id, "customer_communication", `משוב הלקוח: ${text}`, "original", "feedback", "customer", null);
    return ok({ recorded: true }, 201);
  });

  // ---- the agent's sample conversation: fixed lines and answers, real screens ----
  const PAGE = (p) => `${BASE}/pages/${p}`;
  const line = (label, value, type = "text", money = false) => ({ key: "", label, value, raw: value, type, money });
  const card = (id, rev, action, title, lines, button, sensitive, page) => ({ id, rev, action, title, lines, missing: [], ready: true, sensitive, button, page });
  const GIL = "גיל בן דוד";
  const gil = () => { const c = db.customers.find((x) => x.full_name === GIL); return { c, w: c && db.wos.find((x) => x.customer_id === c.id) }; };
  const openCard = () => card("sim-open", 1, "open_job", `פתיחת עבודה – ${GIL}`, [line("שם", GIL), line("טלפון", "050-000-3333"), line("כתובת", "הרצל 3, חיפה"), line("העבודה", "נזילה במקלחת")], "נכון", false, PAGE("home.html"));
  const estimateCard = () => card("sim-estimate", 1, "draft_estimate", `הצעת מחיר – ${GIL}`, [line("ברז", "₪120"), line("עבודה", "₪80"), line("סה\"כ כולל מע\"מ", "₪236")], "שמירת ההצעה", true, PAGE(`customer.html?id=${gil().c.id}`));
  const sendCard = () => card("sim-send", 1, "send_estimate", `שליחת ההצעה – ${GIL}`, [line("לקוח", GIL), line("סכום", "₪236")], "שליחה ללקוח", true, PAGE(`customer.html?id=${gil().c.id}`));
  const SIM = [
    { line: "לקוח חדש, גיל בן דוד, 050-000-3333, הרצל 3 בחיפה, נזילה במקלחת", answer: () => ({ say: "פתיחת עבודה לגיל בן דוד, נזילה במקלחת. הפרטים על המסך. נכון?", cards: [openCard()] }) },
    { line: "רגע, קודם: מה הביקורים שלי היום?", answer: () => ({ say: "הביקורים שאושרו נמצאים על המסך, לפי ימים. העבודה של גיל עוד מחכה לאישור.", navigate: PAGE("appointments.html") }) },
    { line: "נכון", answer: () => {
      const now = Date.now();
      const c = { id: uid(), created_at: iso(now), updated_at: iso(now), full_name: GIL, phone: "050-000-3333", email: null, address: "הרצל 3, חיפה" };
      const w = { id: uid(), created_at: iso(now), updated_at: iso(now), customer_id: c.id, title: "נזילה במקלחת", description: null, address: c.address, status: "open", opened_at: iso(now), completed_at: null };
      db.customers.push(c); db.wos.push(w);
      return { say: "נשמר. נפתחה עבודה לגיל. מה הצעד הבא, הצעת מחיר?", done: "sim-open", navigate: PAGE(`customer.html?id=${c.id}`) };
    } },
    { line: "תכין לו הצעה, ברז 120 ועבודה 80", answer: () => ({ say: "ההצעה לגיל על המסך. הסכום כתוב שם. מאשרים בלחיצה.", cards: [estimateCard()], navigate: PAGE(`customer.html?id=${gil().c.id}`) }) },
    { press: "שמירת ההצעה", approve: () => {
      const { w } = gil(), items = [{ kind: "part", description: "ברז", amount: "120.00" }, { kind: "labor", description: "עבודה", amount: "80.00" }];
      db.ags.push({ id: uid(), work_order_id: w.id, currency: "ILS", terms: "הצעת מחיר", version: 1, status: "draft", created_at: isoMs(Date.now()), items, is_estimate: true, overrun_cap: null, add_vat: true, ...price(items, true) });
      return { say: "ההצעה נשמרה כטיוטה. לשלוח אותה לגיל?", page: PAGE(`customer.html?id=${gil().c.id}`) };
    } },
    { line: "כן, תשלח לו", answer: () => ({ say: "שליחה ללקוח מאשרים רק בלחיצה, גם אחרי שאמרתם כן.", cards: [sendCard()] }) },
    { press: "שליחה ללקוח", approve: () => {
      const { w } = gil();
      db.ags.find((a) => a.work_order_id === w.id).status = "pending";
      return { say: "ההצעה מוכנה אצל גיל לאישור. ההודעה עם הקישור מחכה ללחיצה שלכם.", after: { message: "estimate", work_order_id: w.id } };
    } },
  ];
  const simStep = () => SIM[db.sim || 0];
  const simCards = () => (simStep()?.line === "נכון" || db.sim === 1 ? [openCard()] : simStep()?.press === "שמירת ההצעה" ? [estimateCard()] : simStep()?.press ? [sendCard()] : []);
  const simItems = () => simCards().map((c) => ({ id: c.id, rev: c.rev, title: c.title, missing: [], status: "completed" }));
  const simMoved = () => window.dispatchEvent(new Event("ms-sim"));
  window.msDemoNext = () => { db = load() || db || seed(); return simStep() && { line: simStep().line, press: simStep().press }; };
  R("POST", "/ai/voice/session", () => ok({ id: uid(), sdp: "v=0 demo", max_seconds: 600 }, 201));
  R("DELETE", "/ai/voice/session/[0-9a-f-]+", () => ({ status: 204, body: null }));
  R("GET", "/agent/items", () => ok({ items: simItems(), cards: simCards() }));
  R("POST", "/agent/turn", (_m, b) => {
    const reply = (x) => ok({ say: x.say, cards: x.cards || [], navigate: x.navigate || null, after: null, done: x.done || null, fallback: false, items: simItems() });
    if (b?.start) {
      if (!simStep()) db.sim = 0;
      return reply({ say: "שלום אבי. במה לעזור?" });
    }
    const s = simStep();
    if (!s?.line) return reply({ say: "בהדגמה ממשיכים לפי המשפטים המוכנים.", cards: simCards() });
    const out = s.answer(); db.sim = (db.sim || 0) + 1; setTimeout(simMoved, 400);
    return reply(out);
  });
  R("POST", "/agent/approve", (_m, b) => {
    const s = simStep();
    if (!s?.press || simCards()[0].id !== b?.id) return E(409, "stale_version", "הכרטיס כבר טופל");
    const out = s.approve(); db.sim += 1; setTimeout(simMoved, 400);
    return ok({ say: out.say, page: out.page || null, after: out.after || null, done: b.id });
  });

  async function route(full, init) {
    db = load() || db || seed(); // the conversation and the screen inside it are two windows of one demo
    const u = new URL("http://x" + full), method = (init.method || "GET").toUpperCase();
    let body; try { body = typeof init.body === "string" ? JSON.parse(init.body) : undefined; } catch { body = undefined; }
    const h = {}; for (const [k, v] of Object.entries(init.headers || {})) h[k.toLowerCase()] = v;
    let res = UNAVAILABLE;
    for (const [m, re, fn] of routes) {
      const hit = m === method && re.exec(u.pathname);
      if (hit) { try { res = fn(hit, body, u.searchParams, h); } catch (e) { console.warn("demo route failed", e); res = E(500, "demo_error", "משהו השתבש. נסו שוב."); } break; }
    }
    save();
    await new Promise((r) => setTimeout(r, 30));
    return new Response(res.status === 204 ? null : JSON.stringify(res.body), { status: res.status, headers: { "Content-Type": "application/json" } });
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    if (url.startsWith(API + "/")) return route(url.slice(API.length), init);
    if (url.startsWith(SB + "/auth/v1/")) {
      if (!db) { db = load() || seed(); save(); }
      const r = auth(url.slice((SB + "/auth/v1/").length), init);
      return Promise.resolve(new Response(JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } }));
    }
    return realFetch(input, init);
  };

  // "I am a professional" from the customer's screens: signed in like the landing page does, no password in the demo
  if (location.pathname.endsWith("/start.html") && location.search === "?as=pro") {
    sessionStorage.setItem("ms.session", JSON.stringify({ access_token: "demo.token", refresh_token: "demo-refresh", expires_at: Math.floor(Date.now() / 1000) + 31536000, email: "demo@example.test" }));
    sessionStorage.setItem("ms.terms", "1");
  }

  // ---- demo-only UI: microphone note, WhatsApp message panel ----
  // recording is replaced by a short note; the buttons exist (as in a real browser) and the typed box stays
  const md = navigator.mediaDevices;
  if (!md) Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: () => Promise.reject(new Error("demo")) }, configurable: true });
  else if (!md.getUserMedia) md.getUserMedia = () => Promise.reject(new Error("demo"));
  if (!window.MediaRecorder) window.MediaRecorder = class MediaRecorder { static isTypeSupported() { return false; } };
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest && ev.target.closest(".mic-btn");
    if (!b) return;
    ev.preventDefault(); ev.stopImmediatePropagation();
    if (!b._demoNote) { const n = document.createElement("p"); n.className = "mut demo-mic-note"; n.setAttribute("role", "status"); b._demoNote = n; (b.closest(".field") || b.parentNode).append(n); }
    b._demoNote.textContent = "בדמו – הקלידו";
  }, true);

  function waPanel(href) {
    let text = ""; try { text = new URL(href).searchParams.get("text") || ""; } catch { /* keep empty */ }
    const link = (/https?:\/\/\S*\/pages\/portal\.html#[A-Za-z0-9_-]{43}/.exec(text) || [null])[0];
    document.getElementById("demo-wa")?.remove();
    const dlg = document.createElement("dialog"); dlg.id = "demo-wa"; dlg.className = "demo-wa"; dlg.setAttribute("aria-labelledby", "demo-wa-h");
    const h = document.createElement("h2"); h.id = "demo-wa-h"; h.textContent = "בדמו וואטסאפ לא נפתח. זו ההודעה שהייתה נשלחת ללקוח";
    const pre = document.createElement("pre"); pre.className = "demo-wa-text"; pre.textContent = text;
    const row = document.createElement("div"); row.className = "demo-wa-actions";
    if (link) { const a = document.createElement("a"); a.className = "btn primary"; a.href = link; a.textContent = "לפתוח את הקישור כלקוח"; row.append(a); }
    const close = document.createElement("button"); close.type = "button"; close.className = "btn secondary"; close.textContent = "סגירה"; close.addEventListener("click", () => dlg.close()); row.append(close);
    dlg.append(h, pre, row); dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg); dlg.showModal(); close.focus();
  }
  const open0 = window.open.bind(window);
  window.open = (url, ...rest) => { if (/^https:\/\/wa\.me\//.test(String(url))) { waPanel(String(url)); return null; } return open0(url, ...rest); };
  document.addEventListener("click", (ev) => { const a = ev.target.closest && ev.target.closest('a[href^="https://wa.me/"]'); if (a) { ev.preventDefault(); waPanel(a.href); } }, true);
})();
