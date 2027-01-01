// The gate before first use: a professional who has not accepted the current terms and privacy notice is sent to terms.html (G-02). The answer is remembered for the tab (sessionStorage),
// so every page does not ask again. A network failure never blocks (the page's own calls show the problem); accepting is recorded on the server with the database's clock.
import { api } from "./api.js";

const KEY = "ms.terms";
const done = () => { try { return sessionStorage.getItem(KEY) === "1"; } catch { return false; } };
const remember = () => { try { sessionStorage.setItem(KEY, "1"); } catch { /* only a convenience */ } };

export async function termsGate(name) {
  if (done()) return true;
  try {
    const t = await api("/terms");
    if (t.accepted) { remember(); return true; }
  } catch (e) { if (!e?.status) return true; } // offline only: an HTTP error (401, 500, missing route) never skips the gate
  window.top.location.replace("/pages/terms.html" + (name ? `?next=${name}` : ""));
  return false;
}

export async function acceptTerms() {
  const t = await api("/terms");
  await api("/terms", { method: "POST", body: { version: t.version } });
  remember();
}
