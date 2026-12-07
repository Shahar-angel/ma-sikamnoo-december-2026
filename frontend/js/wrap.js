// The professional's saved profile, fetched once per screen, and the wrapper every customer message gets:
// "שלום <לקוח>, כאן <שם> מ<עסק>." first, the professional's phone on the last line. An empty part is left out, the sentence never breaks.
import { api } from "./api.js";

let profile = null, pending = null;
export const loadProfile = () => (pending ||= api("/profile").then((p) => (profile = p), () => null)); // 404 (no profile yet) or offline: no details, no VAT default
export const vatMode = () => profile?.vat_mode || "add";

export function wrapText(body, customer, p = profile) {
  const name = (p?.full_name || "").trim(), biz = (p?.business_name || "").trim(), phone = (p?.phone || "").trim();
  const who = name ? ` כאן ${name}${biz ? ` מ${/^[A-Za-z0-9]/.test(biz) ? "-" : ""}${biz}` : ""}.` : "";
  return `שלום ${customer},${who} ${body}${phone ? `\nטלפון: ${phone}` : ""}`;
}
