// The ONE routing table of the voice/typing box: text -> where it goes. Pure (no DOM, no network), tested by tests/route.test.mjs.
// Kinds: nav (go to a page, nothing is saved, no "נכון"), propose (open a job), lookup (a customer's card / history / sum / last job),
// profile (profile by voice), visit ("קבע אבחון לאלדד ביום שלישי בעשר"), reschedule, ask (not understood: ONE question that lists what can be said).
export const CAN_DO = "לא הבנתי. אפשר לומר: פתח עבודה, תראה לי את הלקוחות, חפש את משה, מה השבוע שלי, מה המצב אצל דנה, הפרופיל שלי.";
export const PAGES = { customers: ["/pages/customers.html", "הלקוחות"], appointments: ["/pages/appointments.html", "השבוע שלי"], profile: ["/pages/profile.html", "הפרופיל"], home: ["/pages/home.html", "הבית"] };
const dest = (key, extra = "") => ({ kind: "nav", url: PAGES[key][0] + extra, label: PAGES[key][1] });
const GO = "(?:תראה לי|תראי לי|הראה לי|הראי לי|הצג|הצג לי|תפתח|תפתחי|פתח|פתחי|עבור ל|לך ל|קח אותי ל|תעבור ל)";
const DEST = [
  ["customers", new RegExp(`^(?:${GO}\\s+)?(?:את\\s+)?(?:ה)?(?:רשימת\\s+)?(?:ה)?לקוחות(?:\\s+שלי)?$`)],
  ["appointments", new RegExp(`^(?:${GO}\\s+)?(?:את\\s+)?(?:מה\\s+)?(?:ה)?(?:פגישות|יומן|שבוע|לוח\\s+(?:ה)?זמנים)(?:\\s+שלי)?(?:\\s+(?:היום|מחר|הקרובות))?$|^מה יש לי(?:\\s+(?:היום|מחר))?$|^מה התוכנית(?:\\s+(?:להיום|למחר))?$`)],
  ["profile", new RegExp(`^(?:${GO}\\s+)?(?:את\\s+)?(?:ה)?(?:פרופיל(?:\\s+שלי)?|פרטים\\s+שלי|פרטים\\s+אישיים)$|^הפרופיל שלי$|^הפרטים שלי$`)],
  ["home", /^(?:ה)?בית$|^דף הבית$|^חזרה הביתה$|^חזור הביתה$|^למסך הראשי$|^למסך הבית$/],
];
const SEARCH = /^(?:חפש|חפשי|תחפש|תחפשי|מצא|תמצא|תמצאי)\s+(?:לי\s+)?(?:את\s+)?(?:הלקוח(?:ה)?\s+)?(.+)$/;
const OPEN_ONE = new RegExp(`^(?:תפתח|תפתחי|פתח|פתחי|תראה לי|תראי לי|הראה לי|עבור ל|לך ל|קח אותי ל)\\s+(?:את\\s+)?(?:הלקוח(?:ה)?\\s+)?(.+)$`);
const NEW_JOB = /^(?:תפתח|תפתחי|פתח|פתחי|פותח|נפתח)(?:\s+לי)?\s+עבודה(?:\s+חדשה)?(?:\s*[:,\-]\s*|\s+)?(.*)$/;
const PROFILE_SAID = /קוראים לי|שמי |השם שלי/;
const VISIT = /^(?:תקבע|תקבעי|קבע|קבעי|לקבוע)\s+.*(?:אבחון|ביקור|פגישה|עבודה)|^(?:תקבע|תקבעי|קבע|קבעי)\s+(?:אבחון|ביקור|פגישה)/;
const RESCHEDULE = /מאחר|מאחרת|להזיז|לדחות|לשנות מועד|אאחר/;
const LOOKUP = /מה המצב|היסטוריה|היסטוריית|כמה גביתי|כמה שילם|בפעם הקודמת|העבודה האחרונה|מה עשיתי|תראה לי את ההיסטוריה/;
// a loose question about a customer: "מה קורה אצל אמנון לחמי", "מה עם אמנון", "תביא לי את הלקוח לחמי", "הלקוח מהגפן 5"
const WHO = /^(?:מה|איך|איפה|מי)\s.*(?:אצל|עם|קורה|שלום|המצב)|^(?:תביא|תביאי|הבא|תן|תני|תגיד|תגידי|ספר|תספר)(?:\s+לי)?\s+(?:את\s+)?(?:ה)?לקוח|^(?:ה)?לקוח(?:ה)?\s+(?:מ|ב)?[֐-׿'"]+(?:\s+[֐-׿'"]+)?(?:\s+[0-9]+)?$/;
const ASK = { kind: "ask", question: CAN_DO };

export function routeText(raw, page = "home") {
  const t = String(raw || "").trim().replace(/\s+/g, " ").replace(/[?.!,\s]+$/, "");
  if (!t) return ASK;
  if (PROFILE_SAID.test(t)) return { kind: "profile" };
  if (VISIT.test(t)) return { kind: "visit", text: t };
  if (RESCHEDULE.test(t)) return { kind: "reschedule" };
  for (const [key, rx] of DEST) if (rx.test(t)) return dest(key);
  const job = NEW_JOB.exec(t);
  if (job) return job[1].trim() ? { kind: "propose", text: job[1].trim() } : { kind: "ask", question: "מה לומר על העבודה? למשל: דנה כהן, נזילה, אבוא מחר בעשר", keep: true };
  if (WHO.test(t)) return { kind: "lookup", text: t };
  if (LOOKUP.test(t) || /^(?:כמה|מה)\b.*(?:גביתי|עשיתי)/.test(t)) return { kind: "lookup", text: t };
  const find = SEARCH.exec(t);
  if (find) {
    const term = find[1].trim();
    for (const [key, rx] of DEST) if (rx.test(term) || rx.test("ה" + term)) return dest(key);
    return search(term);
  }
  const one = OPEN_ONE.exec(t);
  if (one) {
    const who = one[1].trim();
    for (const [key, rx] of DEST) if (rx.test(who)) return dest(key);
    if (/^עבודה/.test(who)) return { kind: "propose", text: who.replace(/^עבודה(?: חדשה)?\s*/, "") || t };
    return { kind: "lookup", text: `מה המצב אצל ${who}` };
  }
  const words = t.split(" ").length;
  if (page === "customers" && words <= 4 && !/[0-9]/.test(t) && !/[,:]/.test(t)) return search(t);
  if (words === 2 && /^[֐-׿'" -]+$/.test(t)) return { kind: "lookup", text: t }; // just a name ("אמנון לחמי"): who is it
  if (words <= 2 && /^[0-9+ ()-]{7,}$/.test(t)) return { kind: "lookup", text: t }; // just a phone number
  return words >= 3 || /[0-9]/.test(t) ? { kind: "propose", text: t } : ASK;
}

// "דנה כהן מהרצליה" -> the search term is the name; a trailing "מ<place>" / "ב<place>" only narrows what a person means
function search(term) {
  const w = term.split(" ");
  if (w.length > 2 && /^[מב][֐-׿]{3,}$/.test(w[w.length - 1])) w.pop();
  return { kind: "nav", url: PAGES.customers[0] + "?q=" + encodeURIComponent(w.join(" ")), label: `חיפוש: ${w.join(" ")}` };
}
