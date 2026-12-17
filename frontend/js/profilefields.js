// Pure helpers of the profile fields (no page, no network): the website address and the e-mail address. The server applies the same rules again.
const URL_RE = /^https?:\/\/[^\s<>"/?#:@.]+(\.[^\s<>"/?#:@.]+)+(:[0-9]{1,5})?([/?#][^\s<>"]*)?$/;
const EMAIL_RE = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;

// "example.co.il" -> "https://example.co.il"; "" -> null (no website); anything that is not an http(s) address with a dotted host -> undefined (an error)
export function normUrl(v) {
  v = String(v ?? "").trim();
  if (!v) return null;
  if (!v.includes("://")) v = "https://" + v;
  return v.length <= 200 && URL_RE.test(v) ? v : undefined;
}

// a link target that is safe to put in an href: only http and https, else null (never javascript:, data:, mailto:)
export const safeHref = (v) => (typeof v === "string" && /^https?:\/\//i.test(v) && v.length <= 200 && URL_RE.test(v) ? v : null);

// an e-mail address is Latin letters only (a recognizer must never put Hebrew words in it)
export const isEmail = (v) => typeof v === "string" && v.length <= 254 && /^[\x00-\x7F]+$/.test(v) && EMAIL_RE.test(v);
