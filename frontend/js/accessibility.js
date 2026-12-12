// accessibility.html: the statement. From the customer's page the link carries the portal token in the hash (never requested, never stored); the statement then
// shows THIS professional's accessibility contact, read from the same portal answer the customer's page already shows. Without a token: the generic text, placeholders stay.
const token = decodeURIComponent(location.hash.slice(1));
if (token) history.replaceState(null, "", location.pathname + location.search); // the token stays in this variable only

const fill = (id, text, href) => {
  const box = document.getElementById(id);
  if (!box || !text) return false;
  const a = href ? Object.assign(document.createElement("a"), { href, textContent: text }) : null;
  if (a) a.setAttribute("dir", "ltr");
  box.replaceChildren(a || text);
  box.classList.remove("todo");
  return true;
};

async function run() {
  let v;
  try {
    const r = await fetch(window.MS_CONFIG.apiBase + "/portal", { headers: { "X-Portal-Token": token } });
    if (!r.ok) return;
    v = await r.json();
  } catch { return; } // offline or an old link: the generic statement stays
  const p = v.professional || {};
  const name = p.a11y_contact_name || p.full_name, phone = p.a11y_contact_phone || p.phone, mail = p.a11y_contact_email;
  fill("ac-name", name);
  fill("ac-phone", phone, phone && `tel:${phone.replace(/[^0-9+]/g, "")}`);
  fill("ac-mail", mail, mail && `mailto:${mail}`);
  fill("ac-days", "5 ימי עבודה");
  const back = document.getElementById("back-link");
  if (back) { back.textContent = "חזרה לעבודה שלך"; back.addEventListener("click", (ev) => { if (history.length > 1) { ev.preventDefault(); history.back(); } }); }
}
if (token && window.MS_CONFIG) run();
