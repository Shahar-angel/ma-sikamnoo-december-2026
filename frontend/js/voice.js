// One recorder for every mic button. Press to start, press again to stop (or 60 seconds): the recording goes to the server (OpenAI transcription), and the text
// goes to the caller's onText, the same function the browser's recognizer used to feed. Order of fallbacks: server -> the browser's SpeechRecognition (when the
// server says it is not configured, or the browser cannot record) -> typing, which is always on the page.
import { api } from "./api.js";
import { announce } from "./dom.js";

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const MAX_MS = 60000;
const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]; // iPhone Safari records audio/mp4
const FAIL = "ההקלטה לא הצליחה. אפשר להקליד";
const DENIED = "אין הרשאה למיקרופון. לחצו על סמל המנעול ליד כתובת האתר, בחרו הרשאות, מיקרופון, ואפשר. אפשר גם להקליד.";
let serverOff = false; // the server said "not configured": the browser recognizer from now on

export const canServer = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
// Is there any way to speak? When not, the caller hides the mic and the typed box stays.
export const canRecord = () => canServer() || !!SR;

// btn: the caller's button. onText(text): a trimmed, non-empty transcript, to be inserted as text only (never as HTML).
export function attachMic(btn, onText) {
  let stop = null, busy = false;
  const idle = () => { stop = null; btn.removeAttribute("aria-pressed"); };
  const deliver = async (text) => { try { await onText(text); } catch { announce(FAIL, { error: true }); } };

  function viaBrowser() {
    let rec;
    try { rec = new SR(); rec.lang = "he-IL"; rec.interimResults = false; rec.maxAlternatives = 1; } catch { announce(FAIL, { error: true }); return; }
    btn.setAttribute("aria-pressed", "true"); announce("מקליטים…");
    rec.onresult = (ev) => { const v = String(ev.results?.[0]?.[0]?.transcript || "").trim(); if (v) deliver(v); };
    rec.onerror = () => announce(FAIL, { error: true });
    rec.onend = idle;
    stop = () => rec.stop();
    try { rec.start(); } catch { idle(); }
  }

  async function viaServer() {
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch (e) { announce(e && (e.name === "NotAllowedError" || e.name === "SecurityError") ? DENIED : FAIL, { error: true }); return; }
    const release = () => stream.getTracks().forEach((t) => t.stop());
    const type = TYPES.find((t) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
    let rec;
    try { rec = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), audioBitsPerSecond: 32000 }); } catch { release(); announce(FAIL, { error: true }); return; }
    const chunks = []; let timer;
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onerror = () => { clearTimeout(timer); release(); idle(); announce(FAIL, { error: true }); };
    rec.onstop = async () => {
      clearTimeout(timer); release(); idle();
      const blob = new Blob(chunks, { type: String(rec.mimeType || type || "audio/webm").split(";")[0] });
      if (!blob.size) { announce("לא נקלט קול. אפשר לנסות שוב או להקליד", { error: true }); return; }
      busy = true; btn.setAttribute("aria-busy", "true"); announce("מתמללים…");
      try {
        const fd = new FormData(); fd.append("file", blob, "rec");
        const r = await api("/ai/transcribe-audio", { method: "POST", body: fd, timeout: 30000 });
        const text = String((r && r.text) || "").trim();
        if (!text) announce("לא שמענו מילים. אפשר לנסות שוב או להקליד", { error: true }); // an empty answer never overwrites a field
        else await deliver(text);
      } catch (e) {
        if (e.status === 401) return;
        if (e.code === "stt_unavailable") { serverOff = true; if (SR) { announce("מזהים דיבור בעזרת הדפדפן. דברו שוב"); viaBrowser(); return; } }
        announce(e.status && e.code !== "stt_unavailable" ? e.message : FAIL, { error: true });
      } finally { busy = false; btn.removeAttribute("aria-busy"); }
    };
    stop = () => { if (rec.state !== "inactive") rec.stop(); };
    rec.start(); btn.setAttribute("aria-pressed", "true"); announce("מקליטים…");
    timer = setTimeout(stop, MAX_MS);
  }

  btn.addEventListener("click", () => {
    if (stop) { stop(); return; }
    if (busy) return;
    if (canServer() && !serverOff) { busy = true; viaServer().finally(() => { busy = false; }); } else if (SR) viaBrowser(); else announce(FAIL, { error: true });
  });
}
