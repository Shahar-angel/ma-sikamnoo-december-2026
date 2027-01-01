// The app's voice agent, on every signed-in screen (only when LIVE_VOICE is on). The voice model only listens and speaks (OpenAI GPT-Live over
// WebRTC; our server creates the session, the secret never reaches the page); what was said goes to POST /agent/turn, which answers what to say,
// which card to show and where to go. While talking, the screens open in a frame of the same site above the bar, so the conversation is not cut.
// Nothing is saved by this file: a card is approved by a press (agentcard.js) or, for internal things only, by the server on "נכון".
import { api } from "./api.js";
import { announce, clearAnnounce, el, openSheet, put } from "./dom.js";
import { cardNode, messageBox } from "./agentcard.js";
import { showIntro } from "./intro.js";

const SILENCE_MS = 30000, CONNECT_MS = 15000, WARN_S = 60;
// The transcript may trail the request to understand it, and no event says it is complete: a turn waits until it was quiet for QUIET_MS (at most
// QUIET_CAP_MS). Words that still arrive within LATE_MS of sending, with no new request after them, get one more turn.
const QUIET_MS = 400, QUIET_CAP_MS = 1500, LATE_MS = 4000, FOLLOW_MS = 1500, BYE_MS = 8000;
const NOTICED = "ms.agentNotice", MSG = "ms.agentMsg";
const AUDIO = { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } };
const DENIED = "אין הרשאה למיקרופון. לחצו על סמל המנעול ליד כתובת האתר ואפשרו מיקרופון, או הקליטו והקלידו.";
const STATES = { connecting: "מתחבר", listening: "מקשיב", thinking: "מבין", speaking: "מדבר", muted: "מושתק" };
const ENDED = { user: "השיחה הסתיימה", silence: "השיחה הסתיימה כי היה שקט. מה שנאמר נשמר, לוחצים וממשיכים", limit: "נגמר הזמן של השיחה. מה שנאמר נשמר", closed: "השיחה הסתיימה", net: "החיבור נותק. מה שנאמר נשמר", leave: "השיחה הסתיימה", offtopic: "סגרתי את השיחה. כשתצטרכו, לוחצים ומדברים" };

export const agentOn = () => !!(window.MS_CONFIG.live && window.RTCPeerConnection && navigator.mediaDevices?.getUserMedia);
export const framed = window.self !== window.top;

let bar, stateEl, saidEl, startBtn, muteBtn, endBtn, moreBtn, problem, audio, sr;
let call = null, frame = null, sheetLog = null, lastCard = null;
let cards = [], items = [], turns = [], busy = null, waiting = null;
let subject = null, offer = null; // the customer a button beside it was pressed for; the customer of the last offered step
let asked = null; // the one question the agent asked last: {scope, key}

const say = (m) => { sr.textContent = ""; setTimeout(() => { sr.textContent = m; }, 30); };
const store = { get: (k) => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* asked again, no harm */ } } };
const win = () => (frame ? frame.contentWindow : window);
const doc = () => (frame ? frame.contentDocument : document);
const here = () => { const l = win().location.protocol === "about:" ? location : win().location; return l.pathname + l.search; }; // a frame not loaded yet: this page
function context() {
  const l = win().location, page = (l.pathname.match(/([\w-]+)\.html$/) || [])[1] || "home", id = new URLSearchParams(l.search).get("id");
  if (subject && subject.page !== here()) subject = null; // they moved on: the screen speaks for itself
  if (subject) return { screen: page, ids: subject.ids, subject: true };
  return { screen: page, ids: id && page === "customer" ? { customer_id: id } : id && page === "job" ? { work_order_id: id } : {} };
}

// ---- the small microphone beside a customer (ui.js agentMic): open, or go on with, the conversation about them ----
function openAbout({ detail }) {
  if (framed) { window.parent.document.dispatchEvent(new window.parent.CustomEvent("agent:open", { detail: { ...detail } })); return; } // the conversation lives outside the frame
  const ids = Object.fromEntries(["customer_id", "work_order_id"].filter((k) => detail?.[k]).map((k) => [k, detail[k]]));
  if (!agentOn()) { // no agent on this device: the screen of that customer, where everything can be typed
    const to = ids.work_order_id ? `/pages/job.html?id=${encodeURIComponent(ids.work_order_id)}` : ids.customer_id ? `/pages/customer.html?id=${encodeURIComponent(ids.customer_id)}` : null;
    if (to && here() !== to) location.assign(to); else announce("אין כאן שיחה עם הסוכן. אפשר להמשיך בהקלדה ובכפתורים");
    return;
  }
  subject = { ids, page: here() };
  if (call?.started) turn(call, null, true); else talkToAgent();
}
document.addEventListener("agent:open", openAbout);

// What they put off stays on this device and goes with every turn. shortcut: per device, move to the server when people work from two
const listOf = (k) => { try { const v = JSON.parse(store.get(k) || "[]"); return Array.isArray(v) ? v : []; } catch { return []; } };
const keep = (k, more) => store.set(k, JSON.stringify([...new Set([...listOf(k), ...more])].slice(-90)));

// ---- the one written line of the guide (docs/LAUNCH_ROUND.md E2): no sound, no microphone, nothing paid until something is pressed ----
let asking = 0;
async function drawGuide() {
  const d = doc(), main = d?.querySelector("main"), turnNo = ++asking;
  if (!main) return;
  const { screen, ids } = context();
  const query = new URLSearchParams([["screen", screen], ...Object.entries(ids), ...listOf("ms.later").map((s) => ["dismissed", s])]);
  let g;
  try { g = await api(`/agent/guide?${query}`); } catch { return; } // the screens never depend on it
  if (turnNo !== asking || doc() !== d) return;
  d.querySelector(".agent-guide")?.remove();
  const first = g.about && !store.get(`ms.seen.${screen}`);
  if (first) store.set(`ms.seen.${screen}`, "1");
  const later = el("button", { type: "button", class: "link" }, "לא עכשיו");
  const node = el("section", { class: "agent-guide noprint", "aria-label": "מה עכשיו" }, first ? el("p", { class: "mut" }, g.about) : null, el("p", {}, g.text),
    el("div", { class: "row" }, el("a", { class: "btn secondary", href: g.href }, g.label), later));
  later.addEventListener("click", () => { keep("ms.later", [g.sig]); node.remove(); say("בסדר, לא אזכיר את זה"); });
  const slot = d.querySelector("[data-agent-guide]"), content = d.querySelector("#content");
  if ((slot?.dataset.shown || "").split(" ").some((id) => id && g.href.includes(id))) { slot.replaceChildren(); slot.classList.remove("vc-wait"); return; } // its card is already on this screen
  if (slot) slot.replaceChildren(node); else if (content) content.before(node); else main.prepend(node);
}

// The bar has room for a line or two: a long sentence is cut after a whole word; the transcript has all of it.
function showSaid(text) {
  saidEl.textContent = text; saidEl.hidden = !call || !text;
  const words = text.split(" ");
  while (words.length > 1 && saidEl.scrollHeight > saidEl.clientHeight + 1) { words.pop(); saidEl.textContent = `${words.join(" ").replace(/[.,:?]+$/, "")}…`; }
}

// ---- the bar ----
export function mountBar() {
  if (bar || framed || !agentOn()) return;
  startBtn = el("button", { type: "button", class: "btn primary agent-start", id: "agent-start" }, "דברו עם הסוכן");
  muteBtn = el("button", { type: "button", class: "btn secondary", id: "agent-mute", "aria-pressed": "false" }, "השתקה");
  endBtn = el("button", { type: "button", class: "btn secondary", id: "agent-end" }, "סיום");
  moreBtn = el("button", { type: "button", class: "link", id: "agent-more" }, "כל השיחה");
  stateEl = el("p", { class: "agent-state", id: "agent-state" });
  saidEl = el("p", { class: "agent-said", id: "agent-said" }); // not a live region: the agent's voice already says it
  problem = el("p", { class: "warn", id: "agent-problem", hidden: true });
  sr = el("span", { class: "sr-only", role: "status" });
  audio = el("audio", { autoplay: true });
  bar = el("section", { class: "agent-bar idle", "aria-label": "הסוכן" }, stateEl, saidEl, problem, el("div", { class: "agent-row" }, startBtn, muteBtn, endBtn, moreBtn), sr, audio);
  document.body.append(bar);
  document.body.classList.add("has-bar");
  new ResizeObserver(() => document.documentElement.style.setProperty("--bar-h", `${bar.offsetHeight}px`)).observe(bar);
  startBtn.addEventListener("click", talkToAgent);
  endBtn.addEventListener("click", () => finish("user"));
  muteBtn.addEventListener("click", () => {
    if (!call) return;
    const on = muteBtn.getAttribute("aria-pressed") !== "true";
    call.stream?.getAudioTracks().forEach((t) => { t.enabled = !on; });
    muteBtn.setAttribute("aria-pressed", String(on)); muteBtn.textContent = on ? "ביטול השתקה" : "השתקה";
    call.muted = on; show(on ? "muted" : "listening"); say(on ? "המיקרופון מושתק" : "המיקרופון פועל");
    if (on) clearTimeout(call.silence); else quiet(call);
  });
  moreBtn.addEventListener("click", openTranscript);
  bar.addEventListener("click", () => { if (audio.srcObject) audio.play()?.catch(() => {}); });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") finish("leave"); });
  addEventListener("pagehide", () => finish("leave"));
  addEventListener("offline", () => finish("net"));
  show(null);
  drawGuide();
  try { const m = sessionStorage.getItem(MSG); if (m) { sessionStorage.removeItem(MSG); setTimeout(() => announce(m), 300); } } catch { /* no message */ }
}

function show(name) {
  const on = !!call;
  bar.classList.toggle("idle", !on);
  stateEl.hidden = !on; saidEl.hidden = !on || !saidEl.textContent;
  if (name) { stateEl.textContent = STATES[name] || ""; stateEl.dataset.state = name; }
  startBtn.hidden = on; muteBtn.hidden = endBtn.hidden = !on; moreBtn.hidden = !on && !turns.length;
}

// ---- open items: on the home screen, and the card of one of them ----
export async function loadItems() {
  if (!agentOn() || framed) return [];
  try { const r = await api("/agent/items"); items = r.items; cards = r.cards; } catch { /* the screen never depends on it */ }
  return items;
}

function itemsList(onPick) {
  return el("ul", { class: "list", "aria-label": "נושאים פתוחים" }, ...items.map((i) => {
    const b = el("button", { type: "button", class: "item", "data-item": i.id }, el("span", { class: "name" }, i.title),
      el("span", { class: "sub" }, i.missing.length ? `חסר: ${i.missing[0]}` : "מחכה לאישור"));
    b.addEventListener("click", () => { onPick?.(); const c = cards.find((x) => x.id === i.id); if (c) placeCard(c, true); });
    return el("li", {}, b);
  }));
}

export async function homeItems(slot) {
  if (!(await loadItems()).length) return;
  put(slot, el("div", { class: "card", role: "group", "aria-labelledby": "open-h" }, el("h2", { id: "open-h" }, "עוד לא סיימנו"), itemsList()));
}

// ---- the card, in the page's own flow ----
const hooks = {
  changed(c) { cards = cards.map((x) => (x.id === c.id ? c : x)); lastCard = c; },
  dropped(c) { forget(c.id); say("הנושא בוטל"); },
  async stale(c, message) {
    await loadItems();
    const next = cards.find((x) => x.id === c.id);
    if (!next) return;
    placeCard(next, true);
    const note = doc()?.querySelector(".agent-card [role=alert]");
    if (note && next.rev !== c.rev) { note.textContent = message; say(message); }
  },
  async saved(done, node, card) {
    forget(card.id);
    offer = done.offer || null;
    asked = done.ask || null;
    if (done.next) cards = [...cards.filter((x) => x.id !== done.next.id), done.next]; // one card at a time: the next one comes up
    if (cards.length) lastCard = cards.at(-1); // another card is still waiting: the frame shows it again once the screen has redrawn
    showSaid(done.say);
    if (call) tell(call, done.say, null); else turns.push({ who: "agent", text: done.say }); // in a call, its spoken transcript is the line
    if (done.after) { const box = messageBox(done.after); node.replaceWith(box); box.querySelector("button").focus(); announce(done.say); return; }
    if (call) { announce(done.say); node.remove(); go(done.page || here(), true); return; }
    try { sessionStorage.setItem(MSG, done.say); sessionStorage.setItem("ms.nav", "1"); } catch { /* the page still shows it */ }
    location.assign(done.page || location.href);
  },
};
function forget(id) { cards = cards.filter((c) => c.id !== id); items = items.filter((i) => i.id !== id); if (lastCard?.id === id) lastCard = null; }

function placeCard(card, focus = false) {
  const d = doc(), main = d?.querySelector("main");
  if (!main) return;
  const before = lastCard?.id === card.id && lastCard.rev !== card.rev ? lastCard : null;
  lastCard = card;
  const old = d.querySelector(".agent-card");
  if (old?.dataset.card === card.id && Number(old.dataset.rev) === card.rev) { if (focus) old.focus(); return; }
  old?.remove();
  const node = cardNode(card, hooks, before);
  const content = d.querySelector("#content");
  if (content) content.before(node); else main.prepend(node);
  if (focus) node.focus(); else node.scrollIntoView({ block: "nearest" });
  node.querySelector(".row")?.scrollIntoView({ block: "nearest" }); // a tall card on a small phone: the two buttons are what must be seen
}

// ---- the frame: screens change, the conversation stays ----
function openShell() {
  if (frame) return;
  frame = el("iframe", { class: "agent-frame", title: document.title, src: location.href });
  frame.addEventListener("load", () => {
    let d;
    try { d = frame.contentDocument; if (!d?.body || d.location.href === "about:blank") return; } catch { return; }
    history.replaceState(history.state, "", here());
    document.title = d.title; frame.title = d.title;
    const c = lastCard && cards.find((x) => x.id === lastCard.id);
    setTimeout(() => (c ? placeCard(c) : drawGuide()), 150); // after the page drew itself: a card waiting for them comes before advice
  });
  bar.before(frame);
  document.body.classList.add("in-shell");
}

function go(url, reload = false) {
  if (!frame) return;
  const to = new URL(url, location.origin);
  if (to.origin !== location.origin || !to.pathname.startsWith("/pages/")) return;
  document.querySelector("dialog[open]")?.close();
  if (to.pathname + to.search === here()) { if (reload) win().location.reload(); return; }
  try { sessionStorage.setItem("ms.nav", "1"); } catch { /* focus stays where it was */ }
  win().location.assign(to.href);
}

// ---- understanding ----
const userText = () => turns.filter((t) => t.who === "user").map((t) => t.text).join("\n");
const onScreen = () => (lastCard && doc()?.querySelector(".agent-card") ? { id: lastCard.id, rev: lastCard.rev } : null);

async function turn(c, delegation, start = false, follow = false) {
  if (!start) c.sent = follow ? null : { at: performance.now(), text: userText(), delegation }; // one more turn at most
  const words = turns.findLast((t) => t.who === "user"); // an approval in these words is for the card that was there when they began
  const body = { request_id: crypto.randomUUID(), transcript: turns.filter((t) => t.text.trim()).slice(-24).map((t) => ({ who: t.who, text: t.text.slice(-1500) })),
    ...context(), cards: words?.card && !words.used ? [words.card] : [], start, offer: start ? null : offer,
    asked: start ? null : asked, skipped: listOf("ms.skip"), dismissed: listOf("ms.later") };
  const post = () => api("/agent/turn", { method: "POST", body, timeout: 35000 });
  try {
    let out;
    try { out = await post(); } catch (e) { if (e.status) throw e; out = await post(); } // a lost answer: the same request id, nothing runs twice
    if (out.done && words) words.used = true; // one "נכון" saves one thing
    apply(c, out, delegation);
  } catch (e) {
    if (e.status === 401) return;
    trouble(e.message || "לא הצלחתי לבדוק כרגע");
    tell(c, "לא הצלחתי לבדוק כרגע. אפשר להגיד שוב, או להקליט ולהקליד.", delegation);
  }
}

function apply(c, out, delegation) {
  const was = onScreen();
  offer = out.offer || null; // a "כן" counts only right after the offer
  asked = out.ask || null;
  if (out.skip?.length) keep("ms.skip", out.skip);
  if (out.intro) showIntro();
  problem.hidden = true;
  showSaid(out.say);
  items = out.items || items;
  if (out.done) { forget(out.done); doc()?.querySelector(".agent-card")?.remove(); }
  tell(c, out.say, delegation);
  clearTimeout(c.bye);
  if (out.hangup) c.bye = setTimeout(() => { if (call === c) finish("offtopic"); }, BYE_MS); // the server ends the session too
  for (const x of out.cards) cards = [...cards.filter((y) => y.id !== x.id), x];
  if (out.fallback) trouble(out.say);
  const moved = out.navigate && out.navigate !== here();
  if (out.cards.length) {
    if (moved) { lastCard = out.cards[0]; go(out.navigate); } else placeCard(out.cards[0]);
    say(out.cards[0].ready ? "כרטיס מוכן לאישור על המסך" : "כרטיס על המסך");
  } else if (out.navigate) go(out.navigate, !!out.done);
  else if (out.done) go(here(), true);
  if (out.after) doc()?.querySelector("main")?.prepend(messageBox(out.after));
  // words that arrive late were said before the agent's answer: an approval in them is for the card that was there then, never the new one
  const now = onScreen();
  if (out.done || out.cards.length) c.reply = was?.id === now?.id && was?.rev === now?.rev ? null : { card: was, from: null };
}

function trouble(message) { problem.textContent = message; problem.hidden = false; say(message); }

async function quietWords(c) {
  const from = performance.now();
  while (performance.now() - Math.max(from, c.heardAt || 0) < QUIET_MS && performance.now() - from < QUIET_CAP_MS) await new Promise((r) => setTimeout(r, 50));
}

function followUp(c) {
  const sent = c.sent;
  if (call !== c || !sent || userText() === sent.text) return;
  c.sent = null;
  delegate(c, sent.delegation, true);
}

// one turn at a time; words that arrive meanwhile are answered after it, with everything said by then
function delegate(c, delegation, follow = false) {
  clearTimeout(c.late);
  waiting = { c, delegation, follow };
  if (busy) return;
  busy = (async () => {
    while (waiting) {
      const w = waiting; waiting = null;
      if (call === w.c && !w.c.muted) show("thinking");
      await quietWords(w.c);
      await turn(w.c, w.delegation, false, w.follow);
      if (call === w.c && !waiting && !w.c.muted) show("listening");
    }
    busy = null;
  })();
}

function tell(c, content, delegation) {
  if (c && !c.over && c.dc?.readyState === "open" && content) c.dc.send(JSON.stringify({ type: "session.commentary.append", event_id: crypto.randomUUID(), delegation_id: delegation, content }));
}

// ---- the transcript (text only, never HTML) ----
function heard(c, who, ev) {
  const delta = String(ev.delta ?? ""), at = Number(ev.start_ms) || 0;
  let b = turns.at(-1);
  if (!b || b.who !== who || at - b.end > 1500) {
    const before = c.reply && (c.reply.from === null || at < c.reply.from);
    b = { who, text: "", end: at, card: who !== "user" ? null : before ? c.reply.card : onScreen() };
    turns.push(b);
  }
  b.text += delta; b.end = Number(ev.end_ms) || at;
  if (who === "agent") {
    if (c.reply && c.reply.from === null) c.reply.from = at;
    showSaid(b.text);
  } else {
    c.heardAt = performance.now();
    if (c.sent && c.heardAt - c.sent.at < LATE_MS) { clearTimeout(c.late); c.late = setTimeout(() => followUp(c), FOLLOW_MS); }
  }
  drawLog();
}
function drawLog() {
  if (sheetLog?.isConnected) put(sheetLog, ...turns.map((t) => el("li", { class: t.who }, el("span", { class: "who" }, t.who === "user" ? "אתם: " : "הסוכן: "), t.text)));
}
function openTranscript() {
  sheetLog = el("ul", { class: "agent-log", id: "agent-log" });
  const open = items.length ? el("div", {}, el("h3", {}, "עוד לא סיימנו"), itemsList(() => document.querySelector("dialog[open]")?.close())) : null;
  openSheet("השיחה", el("div", {}, turns.length ? sheetLog : el("p", { class: "mut" }, "עוד לא נאמר כלום."), open), moreBtn);
  drawLog();
}

// ---- one call ----
function quiet(c) {
  clearTimeout(c.silence);
  c.silence = setTimeout(() => { if (busy || c.muted) quiet(c); else finish("silence"); }, window.MS_CONFIG.live.silenceMs || SILENCE_MS);
}
function onEvent(c, data) {
  let ev;
  try { ev = JSON.parse(data); } catch { return; }
  if (c.over || !ev) return;
  if (ev.type === "session.started") {
    clearTimeout(c.connect); c.started = true; show("listening"); say("מחוברים. אפשר לדבר"); quiet(c);
    openShell();
    c.warn = setTimeout(() => { trouble(`השיחה מסתיימת בעוד ${WARN_S} שניות`); tell(c, "נשארה דקה לשיחה. אמרו את זה בקצרה.", null); }, Math.max(0, c.max - WARN_S) * 1000);
    c.limit = setTimeout(() => finish("limit"), c.max * 1000);
    turn(c, null, true); // the greeting is the application's
  } else if (ev.type === "session.input_transcript.delta") {
    heard(c, "user", ev); quiet(c); if (!c.muted) show(busy ? "thinking" : "listening");
  } else if (ev.type === "session.output_transcript.delta") {
    heard(c, "agent", ev); quiet(c); if (!c.muted) show("speaking");
    clearTimeout(c.speaking);
    c.speaking = setTimeout(() => { if (call === c && !c.muted) show(busy ? "thinking" : "listening"); }, 1500);
  } else if (ev.type === "session.delegation.created" && ev.delegation?.id) {
    quiet(c); delegate(c, String(ev.delegation.id));
  } else if (ev.type === "session.closed") finish("closed");
  else if (ev.type === "error" && !c.started) fail("השיחה לא נפתחה. אפשר להקליט או להקליד");
}

// The press on any agent button. The first time on this device: what is sent, and one more press.
export function talkToAgent(ev) {
  mountBar();
  if (!bar || call) return;
  if (!store.get(NOTICED)) {
    const ok = el("button", { type: "button", class: "btn primary block", id: "agent-ok" }, "מתחילים לדבר");
    const dlg = openSheet("לפני שמדברים", el("div", { class: "form", id: "agent-notice" },
      el("p", {}, "בזמן שיחה הקול שלכם, ופרטים שצריך בשבילה (כמו שמות, טלפונים וכתובות של לקוחות), נשלחים לשירות חיצוני: OpenAI בארה\"ב."),
      el("p", {}, "אנחנו לא מקליטים את השיחה ולא שומרים את מה שנאמר. שום דבר לא נשלח ללקוח בלי לחיצה שלכם."),
      el("p", {}, el("a", { href: "/pages/privacy.html", target: "_blank", rel: "noopener" }, "מדיניות הפרטיות", el("span", { class: "sr-only" }, " (נפתח בחלון חדש)"))), ok), ev?.currentTarget || startBtn);
    ok.addEventListener("click", () => { store.set(NOTICED, "1"); dlg.close(); begin(); });
    return;
  }
  begin();
}

async function begin() {
  if (call) return;
  const c = call = { over: false, max: window.MS_CONFIG.live.maxSeconds };
  turns = []; offer = asked = null; problem.hidden = true; saidEl.textContent = ""; clearAnnounce();
  muteBtn.setAttribute("aria-pressed", "false"); muteBtn.textContent = "השתקה";
  show("connecting"); say("מתחברים"); endBtn.focus();
  await loadItems();
  try { c.stream = await navigator.mediaDevices.getUserMedia(AUDIO); }
  catch (e) { if (!c.over) fail(e && (e.name === "NotAllowedError" || e.name === "SecurityError") ? DENIED : "אין גישה למיקרופון. אפשר להקליט או להקליד"); return; }
  if (c.over) { release(c); return; }
  try {
    c.connect = setTimeout(() => fail("השיחה לא נפתחה בזמן. אפשר להקליט או להקליד"), CONNECT_MS);
    const pc = c.pc = new RTCPeerConnection();
    pc.addEventListener("track", (e) => { audio.srcObject = new MediaStream([e.track]); audio.play()?.catch(() => trouble("לחצו על הפס למטה כדי לשמוע את הסוכן")); });
    pc.addEventListener("connectionstatechange", () => {
      if (pc.connectionState === "failed") finish("net");
      else if (pc.connectionState === "disconnected") c.drop = setTimeout(() => { if (pc.connectionState !== "connected") finish("net"); }, 5000);
    });
    for (const t of c.stream.getAudioTracks()) pc.addTrack(t, c.stream);
    c.dc = pc.createDataChannel("oai-events");
    c.dc.addEventListener("message", (e) => onEvent(c, e.data));
    c.dc.addEventListener("close", () => { if (!c.over) finish("net"); });
    await pc.setLocalDescription(await pc.createOffer());
    if (pc.iceGatheringState !== "complete") await new Promise((done) => { // what was gathered after 3 seconds is enough to try
      const t = setTimeout(done, 3000);
      pc.addEventListener("icegatheringstatechange", () => { if (pc.iceGatheringState === "complete") { clearTimeout(t); done(); } });
    });
    if (c.over) return;
    const r = await api("/ai/voice/session", { method: "POST", body: { sdp: pc.localDescription.sdp }, timeout: CONNECT_MS });
    c.id = r.id; c.max = r.max_seconds;
    if (c.over) { drop(c); return; } // ended while the server was opening it
    await pc.setRemoteDescription({ type: "answer", sdp: r.sdp });
  } catch (e) { if (!c.over) fail(e && e.status ? e.message : "השיחה לא נפתחה. אפשר להקליט או להקליד"); }
}

const release = (c) => c.stream?.getTracks().forEach((t) => t.stop());
const drop = (c) => { if (c.id) api(`/ai/voice/session/${c.id}`, { method: "DELETE", keepalive: true }).catch(() => {}); };
function fail(message) { finish("error"); trouble(message); }
function finish(why) {
  const c = call;
  if (!c || c.over) return;
  c.over = true; call = null;
  for (const t of ["connect", "silence", "warn", "limit", "speaking", "drop", "late", "bye"]) clearTimeout(c[t]);
  release(c); // the microphone first: whatever else fails, it is off
  try { if (c.dc?.readyState === "open") c.dc.send(JSON.stringify({ type: "session.close" })); c.dc?.close(); c.pc?.close(); } catch { /* already closed */ }
  audio.srcObject = null;
  drop(c);
  show(null);
  if (ENDED[why]) say(ENDED[why]);
  if (frame) { // back to an ordinary page: the one on screen now, with its open items
    try { if (ENDED[why]) sessionStorage.setItem(MSG, ENDED[why]); } catch { /* said already */ }
    // shortcut: a hidden tab keeps the frame until the next press on a link; the microphone is already off
    if (why !== "leave") location.replace(here());
    return;
  }
  if (ENDED[why]) announce(ENDED[why]);
  startBtn.focus();
}
