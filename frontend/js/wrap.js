// The professional's saved profile, fetched once per screen, and the wrapper every customer message gets:
// "שלום <לקוח>, כאן <שם> מ<עסק>." first, the professional's phone on the last line. An empty part is left out, the sentence never breaks.
import { api } from "./api.js";

let profile = null, pending = null;
export const loadProfile = () => (pending ||= api("/profile").then((p) => (profile = p), () => null)); // 404 (no profile yet) or offline: no details, no VAT default
export const vatMode = () => profile?.vat_mode || "add";
export const diagOn = () => profile?.diagnosis_enabled !== false; // the profile switch "ביקורי אבחון": on unless it was turned off (no profile yet: on)

import { wrapText as wrapWith } from "./messages.js";
export const wrapText = (body, customer, p = profile, tail = "") => wrapWith(body, customer, p, tail);
