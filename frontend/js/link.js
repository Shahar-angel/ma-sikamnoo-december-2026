// OUR link inside whatever was pasted (usually the whole WhatsApp message). Pure: no DOM, tested by tests/link.test.mjs.
// Only our own addresses and the customer's page; anything else is refused.
export function findToken(text, origins) {
  for (const m of String(text || "").match(/https?:\/\/[^\s<>"']+/g) || []) {
    let u;
    try { u = new URL(m); } catch { continue; }
    const t = /^#([A-Za-z0-9_-]{43})(?![A-Za-z0-9_-])/.exec(u.hash);
    if (t && origins.includes(u.origin) && u.pathname.endsWith("/portal.html")) return t[1];
  }
  return null;
}
