// "שיחה עם הסוכן": a spoken conversation that opens a job (OpenAI GPT-Live over WebRTC; our server creates the session, the key is never here).
// The live model only talks. When it asks for help, what the professional said goes to the same route as typing (propose-work-order), the same card
// is shown, and the model is handed a short summary that the server built. Nothing is saved by voice: only the "נכון" button on the card saves.
import { api } from "./api.js";
import { clearAnnounce, el, put } from "./dom.js";
import { proposal, proposeFlow, talk } from "./agent.js";

const SILENCE_MS = 20000, CONNECT_MS = 15000, WARN_S = 20;
const NOTICED = "ms.liveNotice"; // the first conversation of the tab asks for one more press, after the notice
const AUDIO = { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } };
const CONFIRM = /^[\s.,!?]*(?:(?:כן|נכון|אוקיי|אוקי|בסדר|מאשר|מאשרים|תשמור|תשמרו|שמור|זהו|מעולה)[\s.,!?]*)+$/;
const NOT_SAVED = "כדי לשמור צריך ללחוץ על הכפתור נכון שעל המסך. בקול לא נשמר שום דבר.";
const DENIED = "אין הרשאה למיקרופון. לחצו על סמל המנעול ליד כתובת האתר ואפשרו מיקרופון, או הקליטו והקלידו.";
const ENDED = {
  user: "השיחה הסתיימה", silence: "השיחה הסתיימה כי היה שקט", limit: "הגעתם לזמן המרבי לשיחה. השיחה הסתיימה", closed: "השיחה הסתיימה",
  net: "החיבור נותק. מה שנאמר נשמר כאן", leave: "השיחה הסתיימה", approved: "השיחה הסתיימה",
};
const STATES = { connecting: "מתחבר", listening: "מקשיב", speaking: "מדבר", thinking: "מבין", ended: "הסתיים", idle: "" };

// box: where the screen lives. back(): restores the home screen.
export function openLive(box, { back }) {
  const bubbles = []; // the transcript: {who: "you"|"agent", text, end, node}
  const asked = [];
  let call = null, card = null, before = null, doneText = "", lastSay = "", busy = null, waiting = null, gone = false, approved = false;

  const h = el("h2", { id: "live-h", tabindex: "-1" }, "שיחה עם הסוכן");
  const state = el("p", { class: "live-state", id: "live-state" });
  const sr = el("span", { class: "sr-only", role: "status" }); // only the few things worth saying over the agent's own voice
  const problem = el("p", { class: "warn", id: "live-problem", hidden: true });
  const warn = el("p", { class: "warn", id: "live-warn", hidden: true }, `השיחה מסתיימת בעוד ${WARN_S} שניות`);
  const hint = el("p", { class: "warn", id: "live-hint", hidden: true }, "כדי לשמור לחצו ״נכון״. בקול לא נשמר כלום.");
  const end = el("button", { type: "button", class: "btn primary block live-end", id: "live-end" }, "סיום השיחה");
  const start = el("button", { type: "button", class: "btn primary block", id: "live-start" }, "התחלת השיחה");
  const sound = el("button", { type: "button", class: "btn secondary block", id: "live-sound", hidden: true }, "להפעלת הקול של הסוכן");
  const other = el("div", { class: "row", id: "live-other" });
  const leave = el("button", { type: "button", class: "link", id: "live-back" }, "חזרה");
  const cardBox = el("div", { id: "live-card" });
  const log = el("ul", { class: "live-log", id: "live-log" });
  const logBox = el("section", { "aria-labelledby": "live-log-h", hidden: true }, el("h3", { id: "live-log-h" }, "מה נאמר"), log);
  const audio = el("audio", { autoplay: true });
  const notice = el("p", { class: "mut", id: "live-notice" }, "בשיחה הקול נשלח בשידור חי לשירות חיצוני (OpenAI בארה\"ב). אנחנו לא מקליטים ולא שומרים אותו. ",
    el("a", { href: "/pages/privacy.html", target: "_blank", rel: "noopener" }, "פרטים", el("span", { class: "sr-only" }, " (נפתח בחלון חדש)")));
  const screen = el("div", { class: "live" }, h, notice, state, problem, warn, start, end, sound, other, cardBox, hint, logBox, leave, sr, audio);
  put(box, screen);

  const say = (m) => { sr.textContent = ""; setTimeout(() => { sr.textContent = m; }, 30); };
  function show(name) {
    state.textContent = STATES[name]; state.dataset.state = name; state.hidden = name === "idle";
    end.hidden = name === "idle" || name === "ended";
    start.hidden = !(name === "idle" || name === "ended");
    start.textContent = name === "ended" ? "שיחה נוספת" : "התחלת השיחה";
  }
  const youSaid = () => bubbles.filter((b) => b.who === "you" && !CONFIRM.test(b.text)).map((b) => b.text.trim()).join(" ").slice(-3000).trim();

  // ---- leaving: to recording or typing with what was said; the card (when there is one) stays where it is ----
  const cfg = { ...proposeFlow(), inline: true, confirming: () => { approved = true; finish("approved"); }, fix: () => toTyping(false) };
  function toTyping(autoMic) {
    const text = youSaid();
    close();
    talk(box, { ...proposeFlow(), back: () => backLink() }, { text, autoMic });
  }
  const backLink = () => { const b = el("button", { type: "button", class: "link" }, "חזרה"); b.addEventListener("click", back); return b; };
  function fallbacks() {
    if (card) { other.replaceChildren(); return; }
    const rec = el("button", { type: "button", class: "btn secondary", id: "live-record" }, "להקליט במקום");
    const type = el("button", { type: "button", class: "btn secondary", id: "live-type" }, "להקליד במקום");
    rec.addEventListener("click", () => toTyping(true)); type.addEventListener("click", () => toTyping(false));
    other.replaceChildren(rec, type);
  }

  // ---- the transcript (text only, never HTML) ----
  function heard(who, ev) {
    const delta = String(ev.delta ?? ""), at = Number(ev.start_ms) || 0;
    let b = bubbles.findLast((x) => x.who === who);
    if (!b || at - b.end > 1500) {
      const node = document.createTextNode("");
      log.append(el("li", { class: who }, el("span", { class: "who" }, who === "you" ? "אתם: " : "הסוכן: "), node));
      b = { who, text: "", node }; bubbles.push(b); logBox.hidden = false;
    }
    b.text += delta; b.end = Number(ev.end_ms) || at; b.node.textContent = b.text;
  }

  // ---- understanding: the existing route, then the server's summary for the agent to say ----
  function cue() {
    hint.hidden = !card;
    card?.yes.classList.add("cue");
    if (card) say("כדי לשמור לחצו על הכפתור נכון");
  }
  function tell(c, content, delegation) {
    lastSay = content;
    if (c && !c.over && c.dc.readyState === "open") c.dc.send(JSON.stringify({ type: "session.commentary.append", event_id: crypto.randomUUID(), delegation_id: delegation, content }));
  }
  async function understand(c, delegation) {
    const text = youSaid();
    if (!text) return;
    if (text === doneText) { // nothing new about the job: "נכון" gets "press the button", anything else the last answer again
      const last = bubbles.findLast((b) => b.who === "you");
      tell(c, (!CONFIRM.test(last.text) && lastSay) || NOT_SAVED, delegation); return;
    }
    try {
      const task = await cfg.ask(text);
      if (gone || approved) return; // an approved card is not refilled
      doneText = text; // only what was really checked: a failure is tried again with the next words or at the end
      if (task.status === "needs_clarification") { tell(c, `שאלו רק: ${task.result.question}`, delegation); problem.textContent = task.result.question; problem.hidden = false; return; }
      if (task.status !== "completed") { tell(c, "לא הצלחתי להבין. בקשו לנסח אחרת.", delegation); return; }
      problem.hidden = true;
      if (card) card.update(task); else { card = proposal(cardBox, cfg, task, text); other.replaceChildren(); }
      const now = card.form.peek(), r = await api("/ai/voice/say", { method: "POST", body: { card: now, before, asked } });
      if (gone) return;
      before = now;
      if (r.ask) asked.push(r.ask);
      tell(c, r.say, delegation);
    } catch (e) {
      if (e.status === 401 || gone) return;
      problem.textContent = e.message; problem.hidden = false; say(e.message);
      tell(c, "לא הצלחתי לבדוק כרגע. אמרו שמה שנאמר מופיע על המסך ואפשר להקליד.", delegation);
    }
  }
  // one check at a time; a request that arrives meanwhile is answered after it, with everything said by then
  function delegate(c, delegation) {
    waiting = { c, delegation };
    if (busy) return;
    busy = (async () => {
      while (waiting && !gone) {
        const w = waiting; waiting = null;
        if (!w.c.over) show("thinking");
        await new Promise((r) => setTimeout(r, w.c.over ? 0 : 500)); // the last words of the transcript may still be on the way
        if (gone) break;
        await understand(w.c, w.delegation);
        if (!w.c.over && !waiting) show("listening");
      }
      busy = null;
    })();
  }

  // ---- one call ----
  function quiet(c) {
    clearTimeout(c.silence);
    c.silence = setTimeout(() => { if (busy) quiet(c); else finish("silence"); }, SILENCE_MS);
  }
  function onEvent(c, data) {
    let ev;
    try { ev = JSON.parse(data); } catch { return; }
    if (c.over || !ev) return;
    if (ev.type === "session.started") {
      clearTimeout(c.connect); c.started = true; show("listening"); say("מחוברים. אפשר לדבר"); quiet(c);
      c.warn = setTimeout(() => { warn.hidden = false; say(warn.textContent); tell(c, `נשארו ${WARN_S} שניות לשיחה. אמרו את זה בקצרה.`, null); }, Math.max(0, c.max - WARN_S) * 1000);
      c.limit = setTimeout(() => finish("limit"), c.max * 1000);
    } else if (ev.type === "session.input_transcript.delta") {
      heard("you", ev); quiet(c); show(busy ? "thinking" : "listening"); // speaking over the agent: it stops by itself (full duplex), the state follows
      clearTimeout(c.confirm);
      c.confirm = setTimeout(() => { const last = bubbles.findLast((b) => b.who === "you"); if (last && CONFIRM.test(last.text)) cue(); }, 900);
    } else if (ev.type === "session.output_transcript.delta") {
      heard("agent", ev); quiet(c); show("speaking");
      clearTimeout(c.speaking);
      c.speaking = setTimeout(() => { if (!c.over) show(busy ? "thinking" : "listening"); }, 1500);
    } else if (ev.type === "session.delegation.created" && ev.delegation?.id) {
      quiet(c); delegate(c, String(ev.delegation.id));
    } else if (ev.type === "session.closed") finish("closed");
    else if (ev.type === "error" && !c.started) fail("השיחה לא נפתחה. אפשר להקליט או להקליד");
  }

  async function begin() {
    if (call && !call.over) return;
    const c = call = { over: false, max: window.MS_CONFIG.live.maxSeconds };
    problem.hidden = true; warn.hidden = true; other.replaceChildren(); clearAnnounce();
    bubbles.forEach((b) => { b.end = -Infinity; }); // a new call: its clock starts again
    show("connecting"); say("מתחברים"); end.focus();
    try {
      c.stream = await navigator.mediaDevices.getUserMedia(AUDIO);
    } catch (e) { if (!c.over) fail(e && (e.name === "NotAllowedError" || e.name === "SecurityError") ? DENIED : "אין גישה למיקרופון. אפשר להקליט או להקליד"); return; }
    if (c.over) { release(c); return; }
    try {
      c.connect = setTimeout(() => fail("השיחה לא נפתחה בזמן. אפשר להקליט או להקליד"), CONNECT_MS);
      const pc = c.pc = new RTCPeerConnection();
      pc.addEventListener("track", (ev) => { audio.srcObject = new MediaStream([ev.track]); audio.play()?.catch(() => { sound.hidden = false; }); });
      pc.addEventListener("connectionstatechange", () => {
        if (pc.connectionState === "failed") finish("net");
        else if (pc.connectionState === "disconnected") c.drop = setTimeout(() => { if (pc.connectionState !== "connected") finish("net"); }, 5000);
      });
      for (const t of c.stream.getAudioTracks()) pc.addTrack(t, c.stream);
      c.dc = pc.createDataChannel("oai-events");
      c.dc.addEventListener("message", (ev) => onEvent(c, ev.data));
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
    } catch (e) {
      if (!c.over) fail(e && e.status ? e.message : "השיחה לא נפתחה. אפשר להקליט או להקליד");
    }
  }

  const release = (c) => c.stream?.getTracks().forEach((t) => t.stop());
  const drop = (c) => { if (c.id) api(`/ai/voice/session/${c.id}`, { method: "DELETE", keepalive: true }).catch(() => {}); }; // the server ends it at the provider too
  function fail(message) {
    finish("error");
    problem.textContent = message; problem.hidden = false; say(message);
  }
  function finish(why) {
    const c = call;
    if (!c || c.over) return;
    c.over = true;
    for (const t of ["connect", "silence", "warn", "limit", "speaking", "confirm", "drop"]) clearTimeout(c[t]);
    release(c); // the microphone first: whatever else fails, it is off
    try { if (c.dc?.readyState === "open") c.dc.send(JSON.stringify({ type: "session.close" })); c.dc?.close(); c.pc?.close(); } catch { /* already closed */ }
    audio.srcObject = null; sound.hidden = true; warn.hidden = true;
    drop(c);
    const hadFocus = document.activeElement === end;
    show("ended"); fallbacks();
    if (ENDED[why]) say(ENDED[why]);
    state.textContent = ENDED[why] || STATES.ended;
    if (hadFocus) start.focus();
    // words that were not checked yet still reach the card
    if (!approved && youSaid() && youSaid() !== doneText) delegate(c, null);
  }

  const hidden = () => { if (document.visibilityState === "hidden") finish("leave"); };
  const away = () => finish("leave");
  const offline = () => finish("net");
  document.addEventListener("visibilitychange", hidden); addEventListener("pagehide", away); addEventListener("offline", offline);
  function close() {
    finish("leave"); gone = true;
    document.removeEventListener("visibilitychange", hidden); removeEventListener("pagehide", away); removeEventListener("offline", offline);
  }

  start.addEventListener("click", () => { try { sessionStorage.setItem(NOTICED, "1"); } catch { /* asked once more at most */ } begin(); });
  end.addEventListener("click", () => finish("user"));
  sound.addEventListener("click", () => { audio.play()?.then(() => { sound.hidden = true; }).catch(() => {}); });
  leave.addEventListener("click", () => { close(); back(); });
  cardBox.addEventListener("input", () => { if (call && call.started && !call.over) quiet(call); }); // editing by hand is not silence

  show("idle"); fallbacks(); h.focus();
  let seen = false;
  try { seen = sessionStorage.getItem(NOTICED) === "1"; } catch { /* ask */ }
  if (seen) begin();
}
