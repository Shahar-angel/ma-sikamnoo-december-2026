// The professional's saved profile, fetched once per screen, and the wrapper every customer message gets:
// "שלום <לקוח>, כאן <שם> מ<עסק>." first, the professional's phone on the last line. An empty part is left out, the sentence never breaks.
import { api } from "./api.js";

let profile = null, pending = null;
const KEY = "ms.switches"; // the last known switches: a failed fetch must not flip "ביקורי אבחון" back on (the server enforces it too)
const remember = (p) => { try { sessionStorage.setItem(KEY, JSON.stringify({ vat_mode: p.vat_mode, diagnosis_enabled: p.diagnosis_enabled })); } catch { /* only a convenience */ } };
export const loadProfile = () => (pending ||= api("/profile").then((p) => { remember(p); return (profile = p); }, (e) => {
  if (e.status === 404) return (profile = null); // no profile yet: the defaults
  pending = null; // offline or a server error: try again next time, and keep what was last known
  try { profile ||= JSON.parse(sessionStorage.getItem(KEY)); } catch { /* none */ }
  return profile;
}));
export const vatMode = () => profile?.vat_mode || "add";
export const diagOn = () => profile?.diagnosis_enabled !== false; // the profile switch "ביקורי אבחון": on unless it was turned off (no profile yet: on)

import { wrapText as wrapWith } from "./messages.js";
export const wrapText = (body, customer, p = profile, tail = "") => wrapWith(body, customer, p, tail);
