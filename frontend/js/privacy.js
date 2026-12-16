// privacy.html: the operator's name and e-mail come from the site settings (served in /config.js, never in the repo). Blank: the marked placeholder stays.
import { fillSite } from "./site.js";

const o = window.MS_CONFIG?.site?.operator || {};
fillSite("pv-name", o.name);
fillSite("pv-mail", o.email, o.email && `mailto:${o.email}`);
const back = document.getElementById("back-link");
if (back) back.addEventListener("click", (ev) => { if (history.length > 1 && document.referrer.startsWith(location.origin)) { ev.preventDefault(); history.back(); } });
