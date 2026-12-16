// accessibility.html: the statement. The operator's coordinator, the dates and the answer time come from the site settings (/config.js, set per environment, never in the repo);
// a blank one keeps its marked placeholder. From the customer's page the link carries the portal token in the hash (never requested, never stored); the statement then ALSO
// shows THIS professional's own accessibility contact, only the parts they filled in (no fallback to their name or phone).
import { fillSite } from "./site.js";

const token = decodeURIComponent(location.hash.slice(1));
if (token) history.replaceState(null, "", location.pathname + location.search); // the token stays in this variable only

const a = window.MS_CONFIG?.site?.a11y || {};
fillSite("ac-name", a.name);
fillSite("ac-mail", a.email, a.email && `mailto:${a.email}`);
fillSite("ac-phone", a.phone, a.phone && `tel:${a.phone.replace(/[^0-9+]/g, "")}`);
fillSite("ac-audit", a.auditDate);
fillSite("ac-updated", a.updatedDate);
if (a.responseDays) document.getElementById("ac-days").textContent = String(a.responseDays);

async function run() {
  let v;
  try {
    const r = await fetch(window.MS_CONFIG.apiBase + "/portal", { headers: { "X-Portal-Token": token } });
    if (!r.ok) return;
    v = await r.json();
  } catch { return; } // offline or an old link: the generic statement stays
  const p = v.professional || {};
  const shown = [fillSite("pc-name", p.a11y_contact_name), fillSite("pc-phone", p.a11y_contact_phone, p.a11y_contact_phone && `tel:${p.a11y_contact_phone.replace(/[^0-9+]/g, "")}`),
    fillSite("pc-mail", p.a11y_contact_email, p.a11y_contact_email && `mailto:${p.a11y_contact_email}`)];
  ["pc-name", "pc-phone", "pc-mail"].forEach((id, i) => { document.getElementById(id + "-li").hidden = !shown[i]; });
  document.getElementById("pro-contact").hidden = !shown.some(Boolean);
  const back = document.getElementById("back-link");
  if (back) { back.textContent = "חזרה לעבודה שלך"; back.addEventListener("click", (ev) => { if (history.length > 1) { ev.preventDefault(); history.back(); } }); }
}
if (token && window.MS_CONFIG) run();
