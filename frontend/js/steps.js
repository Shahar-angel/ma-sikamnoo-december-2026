// One history entry per screen of a multi-step flow, so the browser's back button and the in-app "חזרה" both go back ONE screen and keep what was collected.
// A step is a function that draws its screen again (from data the flow keeps in memory or in sessionStorage). Reload: the entries stay, the draw functions do not,
// so a step that must survive a reload also keeps its own draft in sessionStorage (see draft()).
const draws = new Map();
let seq = 0;

// a new screen: draw() runs now (unless quiet: the entry only holds its place in the history) and again on back / forward to it
export function step(draw, state = {}, { quiet = false } = {}) {
  const id = `s${Date.now().toString(36)}${++seq}`;
  draws.set(id, draw);
  history.pushState({ ...state, ms: id }, "");
  current = id;
  if (!quiet) draw();
  return id;
}
// the first screen of a flow: the current entry becomes it (no new entry)
export function base(draw, state = {}) {
  const id = `s${Date.now().toString(36)}${++seq}`;
  draws.set(id, draw);
  history.replaceState({ ...state, ms: id }, "");
  current = id;
  return id;
}
// the in-app "חזרה" is the browser's back
export const back = () => history.back();

let current = ""; // the screen that is showing: closing a sheet pops an entry of the same screen, which is not a reason to draw again
addEventListener("popstate", (ev) => {
  const id = ev.state && ev.state.ms, d = id && draws.get(id);
  if (!d || id === current) return;
  current = id; d(ev.state);
});

// a small draft in sessionStorage: load() -> object | null, save(obj), clear()
export function draft(key) {
  const k = "ms.d." + key;
  return {
    load() { try { return JSON.parse(sessionStorage.getItem(k)); } catch { return null; } },
    save(v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch { /* storage full or blocked: the draft is only a convenience */ } },
    clear() { try { sessionStorage.removeItem(k); } catch { /* ignore */ } },
  };
}
