// Demo only: the voice agent as a clearly labelled scripted conversation. The screens, the bar and the cards are the app's own code;
// what is replaced is the voice connection (no microphone, no audio, nothing leaves the browser) and the server's answers (mock.js).
(() => {
  "use strict";
  try { localStorage.setItem("ms.agentNotice", "1"); } catch { /* the real first-use notice then shows, harmless */ } // nothing is sent in the demo
  const md = navigator.mediaDevices;
  if (md) md.getUserMedia = () => Promise.resolve(new MediaStream());

  let channel = null, clock = 0;
  const emit = (ev) => channel?.listeners.message?.({ data: JSON.stringify(ev) });
  const speech = (type, delta) => { clock += 5000; emit({ type, delta, start_ms: clock, end_ms: clock + 100 }); };
  window.RTCPeerConnection = class {
    iceGatheringState = "complete"; connectionState = "connected";
    addEventListener() {} addTrack() {} close() {}
    createDataChannel() {
      channel = {
        readyState: "open", listeners: {},
        addEventListener(name, fn) { this.listeners[name] = fn; },
        send: (raw) => { const m = JSON.parse(raw); if (m.type === "session.commentary.append") setTimeout(() => speech("session.output_transcript.delta", m.content), 50); },
        close() { this.readyState = "closed"; setTimeout(draw, 0); },
      };
      return channel;
    }
    async createOffer() { return { type: "offer", sdp: "v=0 demo" }; }
    async setLocalDescription(d) { this.localDescription = d; }
    async setRemoteDescription() { setTimeout(() => { emit({ type: "session.started" }); draw(); }, 100); }
  };
  if (window.self !== window.top) return; // the screen inside the conversation: the panel belongs to the outer page only

  let panel = null;
  function draw() {
    const bar = document.querySelector(".agent-bar");
    if (!bar) return;
    if (bar.classList.contains("idle")) { panel?.remove(); panel = null; return; }
    if (!panel?.isConnected) {
      panel = document.createElement("div"); panel.className = "demo-sim"; panel.setAttribute("role", "group"); panel.setAttribute("aria-label", "הדגמה: שיחה לדוגמה");
      bar.prepend(panel);
    }
    const next = window.msDemoNext();
    const tag = document.createElement("strong"); tag.textContent = "הדגמה: שיחה לדוגמה";
    let body;
    if (next?.line) {
      body = document.createElement("button"); body.type = "button"; body.className = "btn secondary"; body.id = "demo-say"; body.textContent = `לומר: "${next.line}"`;
      body.addEventListener("click", () => { body.setAttribute("aria-disabled", "true"); body.onclick = null; speech("session.input_transcript.delta", next.line); emit({ type: "session.delegation.created", delegation: { id: "demo" } }); }, { once: true });
    } else {
      body = document.createElement("p"); body.id = "demo-note";
      body.textContent = next?.press ? `עכשיו לוחצים בכרטיס על "${next.press}".` : "סוף השיחה לדוגמה. לסוכן אמיתי, שמבין כל דיבור, צריך חשבון.";
    }
    panel.replaceChildren(tag, body);
  }
  addEventListener("ms-sim", () => setTimeout(() => { draw(); document.getElementById("demo-say")?.focus({ preventScroll: true }); }, 0));
})();
