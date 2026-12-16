// One recorder for every mic button. Press to start, press again to stop (or at the limit: 30 seconds for a field, 120 for the opening and the visit notes): the recording
// goes to the server (OpenAI transcription), and the text goes to the caller's onText. Order of fallbacks: server -> the browser's SpeechRecognition (when the server says it
// is not configured, or the browser cannot record) -> typing, which is always on the page.
// Three states that cannot be missed, each said in words (a live region), never by colour alone:
//   מקשיב  : the button is red and pulses, level bars move with the voice, a timer runs, "לחצו לסיום"
//   מעבד…  : a spinner, the button is disabled
//   נקלט   : a short confirmation with the start of the text
import { api } from "./api.js";
import { announce } from "./dom.js";

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const SHORT_MS = 30000, LONG_MS = 120000;
const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]; // iPhone Safari records audio/mp4
const FAIL = "ההקלטה לא הצליחה. אפשר להקליד";
const DENIED = "אין הרשאה למיקרופון. לחצו על סמל המנעול ליד כתובת האתר, בחרו הרשאות, מיקרופון, ואפשר. אפשר גם להקליד.";
const AUDIO = { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }; // a phone in a noisy room: the browser cleans the voice first
let serverOff = false; // the server said "not configured": the browser recognizer from now on
let active = null; // the recording that is running: only one at a time
const NOTICED = "ms.micNotice"; // the one-line notice is shown with the first recording of the tab (G-02)
const noticed = () => { try { return sessionStorage.getItem(NOTICED) === "1"; } catch { return true; } };

export const canServer = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
// Is there any way to speak? When not, the caller hides the mic and the typed box stays.
export const canRecord = () => canServer() || !!SR;
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const reduced = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

// btn: the caller's button. onText(text): a trimmed, non-empty transcript, to be inserted as text only (never as HTML).
// long: the opening or visit notes: up to 120 seconds and the stronger model on the server.
// lang: "he" (default) or "en" (an e-mail address: the server transcribes in English and the browser recognizer is told so).
export function attachMic(btn, onText, { long = false, lang = "he" } = {}) {
  let stop = null, busy = false, status = null, bars = null, notice = null, tick = 0, shown = 0, hide = 0, showNotice = false;
  const label = btn.getAttribute("aria-label") || "הקלטה";
  const max = long ? LONG_MS : SHORT_MS;

  // the status line next to the button: created on first use (the button is on the page by then)
  function ui() {
    if (status) return status;
    bars = document.createElement("span"); bars.className = "mic-bars"; bars.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 5; i++) bars.append(document.createElement("i"));
    const spin = document.createElement("span"); spin.className = "mic-spin"; spin.setAttribute("aria-hidden", "true");
    const time = document.createElement("span"); time.className = "mic-time"; time.setAttribute("aria-hidden", "true");
    const msg = document.createElement("span"); msg.className = "mic-msg";
    notice = document.createElement("span"); notice.className = "mic-notice"; notice.hidden = true;
    const more = Object.assign(document.createElement("a"), { href: "/pages/privacy.html", target: "_blank", rel: "noopener", textContent: "פרטים" });
    const sr = Object.assign(document.createElement("span"), { className: "sr-only", textContent: " (נפתח בחלון חדש)" });
    notice.append("ההקלטה נשלחת לתמלול בשירות חיצוני. ", more, sr);
    status = document.createElement("span"); status.className = "mic-state sr-only"; status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite"); // never hidden: a live region that is created hidden may not announce
    status.append(bars, spin, time, msg, notice);
    (btn.closest(".field") || btn.parentNode).append(status);
    return status;
  }
  // state: "listening" | "processing" | "captured" | "idle"
  function show(state, text = "") {
    clearTimeout(hide);
    const s = ui();
    s.classList.toggle("sr-only", state === "idle"); s.dataset.state = state; // only the text changes: the region stays in the page
    s.querySelector(".mic-msg").textContent = text;
    if (state === "listening" && !showNotice && !noticed()) { showNotice = true; try { sessionStorage.setItem(NOTICED, "1"); } catch { /* shown once more at most */ } }
    notice.hidden = !(showNotice && state === "listening");
    if (state !== "listening") showNotice = false; // once per tab: the next recording of this button has no notice
    btn.classList.toggle("rec", state === "listening");
    if (state === "processing") btn.setAttribute("aria-disabled", "true"); else btn.removeAttribute("aria-disabled"); // not "disabled": the focused button keeps its focus (busy guards the click)
    if (state === "listening") btn.setAttribute("aria-pressed", "true"); else btn.removeAttribute("aria-pressed"); // the name stays; aria-pressed says it is recording
    if (state === "processing") btn.setAttribute("aria-busy", "true"); else btn.removeAttribute("aria-busy");
    if (state === "captured") hide = setTimeout(() => show("idle"), 3500);
  }
  const fail = (m) => { stopMeter(); show("idle"); announce(m, { error: true }); };

  // elapsed timer and the level bars (not under "reduce motion": the words and the timer stay)
  let meter = null;
  function startMeter(stream) {
    shown = Date.now();
    const time = ui().querySelector(".mic-time");
    const paint = () => { const s = (Date.now() - shown) / 1000; time.textContent = clock(s); if (Math.round(s) === Math.round(max / 1000) - 10) ui().querySelector(".mic-msg").textContent = "מקשיב. עוד 10 שניות. לחצו לסיום"; };
    paint(); tick = setInterval(paint, 250);
    if (reduced()) return;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext, ctx = new Ctx(), src = ctx.createMediaStreamSource(stream), an = ctx.createAnalyser();
      an.fftSize = 256; src.connect(an);
      const data = new Uint8Array(an.frequencyBinCount), items = [...bars.children];
      let raf = 0;
      const draw = () => {
        an.getByteTimeDomainData(data);
        let sum = 0; for (const v of data) sum += (v - 128) * (v - 128);
        const level = Math.min(1, Math.sqrt(sum / data.length) / 40); // 0..1
        items.forEach((b, i) => { b.style.height = `${6 + Math.round(level * (10 + ((i + 1) * 7) % 16))}px`; });
        raf = requestAnimationFrame(draw);
      };
      draw();
      meter = () => { cancelAnimationFrame(raf); try { ctx.close(); } catch { /* ignore */ } };
    } catch { meter = null; } // no analyser (an old browser): the timer and the words still show it
  }
  function stopMeter() { clearInterval(tick); if (meter) { meter(); meter = null; } }

  const deliver = async (text) => {
    try { if ((await onText(text)) === false) show("idle"); else show("captured", `נקלט: ${text.length > 40 ? text.slice(0, 40) + "…" : text}`); } // onText returns false when it refused the text and said why itself
    catch { show("idle"); announce(FAIL, { error: true }); }
  };

  function viaBrowser() {
    let rec;
    try { rec = new SR(); rec.lang = lang === "en" ? "en-US" : "he-IL"; rec.interimResults = false; rec.maxAlternatives = 1; } catch { fail(FAIL); return; }
    show("listening", "מקשיב. דברו. לחצו לסיום");
    rec.onresult = (ev) => { const v = String(ev.results?.[0]?.[0]?.transcript || "").trim(); if (v) deliver(v); else show("idle"); };
    rec.onerror = () => fail(FAIL);
    rec.onend = () => { stop = null; stopMeter(); active = null; if (status && status.dataset.state === "listening") show("idle"); };
    stop = () => rec.stop();
    active = stop;
    try { rec.start(); startMeter({ getTracks: () => [] }); } catch { stop = null; show("idle"); }
  }

  async function viaServer() {
    show("processing", "מכינים את המיקרופון…");
    btn.removeAttribute("aria-disabled"); // a pending permission prompt is not "processing": the button stays pressable
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia(AUDIO); }
    catch (e) { fail(e && (e.name === "NotAllowedError" || e.name === "SecurityError") ? DENIED : FAIL); return; }
    const release = () => stream.getTracks().forEach((t) => t.stop());
    const type = TYPES.find((t) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
    let rec;
    try { rec = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), audioBitsPerSecond: 64000 }); } catch { release(); fail(FAIL); return; }
    const chunks = []; let timer;
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onerror = () => { clearTimeout(timer); stopMeter(); release(); stop = null; active = null; fail(FAIL); };
    rec.onstop = async () => {
      clearTimeout(timer); stopMeter(); release(); stop = null; active = null;
      const blob = new Blob(chunks, { type: String(rec.mimeType || type || "audio/webm").split(";")[0] });
      if (!blob.size) { fail("לא נקלט קול. אפשר לנסות שוב או להקליד"); return; }
      busy = true; show("processing", "מעבד…");
      try {
        const fd = new FormData(); fd.append("file", blob, "rec");
        const r = await api(`/ai/transcribe-audio${long ? "?long=true" : ""}${lang === "en" ? (long ? "&" : "?") + "lang=en" : ""}`, { method: "POST", body: fd, timeout: long ? 90000 : 30000 });
        const text = String((r && r.text) || "").trim();
        if (!text) fail("לא שמענו מילים. אפשר לנסות שוב או להקליד"); // an empty answer never overwrites a field
        else await deliver(text);
      } catch (e) {
        if (e.status === 401) { show("idle"); return; }
        if (e.code === "stt_unavailable") { serverOff = true; if (SR) { show("idle"); announce("מזהים דיבור בעזרת הדפדפן. דברו שוב"); viaBrowser(); return; } }
        fail(e.status && e.code !== "stt_unavailable" ? e.message : FAIL);
      } finally { busy = false; }
    };
    stop = () => { if (rec.state !== "inactive") { try { rec.requestData(); } catch { /* ignore */ } rec.stop(); } };
    active = stop;
    rec.start(1000); // a chunk every second: nothing is lost if the page is slow at the end
    show("listening", "מקשיב. דברו. לחצו לסיום");
    startMeter(stream);
    timer = setTimeout(() => { announce("הגעתם לזמן המקסימלי. ההקלטה נשלחת"); stop?.(); }, max);
  }

  if (btn.parentNode) ui(); // the live region exists before the first message, so it is announced: now, or (a button not in the page yet) when the user reaches it
  else for (const ev of ["focus", "pointerdown"]) btn.addEventListener(ev, ui, { once: true });
  btn.addEventListener("click", () => {
    if (stop) { stop(); return; }
    if (busy) return;
    if (active) active(); // another mic is recording: it ends first
    if (canServer() && !serverOff) { busy = true; viaServer().finally(() => { busy = false; }); } else if (SR) viaBrowser(); else announce(FAIL, { error: true });
  });
}
