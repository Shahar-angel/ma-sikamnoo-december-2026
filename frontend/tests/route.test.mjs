// The routing table of the voice box: every phrase goes where it should. Run: node route.test.mjs
import { routeText, CAN_DO } from "../js/route.js";
const C = "/pages/customers.html", A = "/pages/appointments.html", P = "/pages/profile.html", H = "/pages/home.html";
const WANT = [ // [phrase, page, kind, url | text]
  ["לקוחות", "home", "nav", C], ["תראה לי את הלקוחות", "home", "nav", C], ["פתח את הלקוחות", "home", "nav", C], ["רשימת הלקוחות", "home", "nav", C],
  ["חפש את משה", "home", "nav", C + "?q=" + encodeURIComponent("משה")], ["תחפש לי את דנה כהן", "customers", "nav", C + "?q=" + encodeURIComponent("דנה כהן")],
  ["דנה כהן מהרצליה", "customers", "nav", C + "?q=" + encodeURIComponent("דנה כהן")], ["חפש את הפגישות", "home", "nav", A],
  ["תפתח את דנה כהן", "home", "lookup", "מה המצב אצל דנה כהן"], ["תראה לי את דנה", "home", "lookup", "מה המצב אצל דנה"], ["פתח את הלקוחה דנה", "home", "lookup", "מה המצב אצל דנה"],
  ["הפגישות שלי", "home", "nav", A], ["מה הפגישות שלי?", "home", "nav", A], ["מה יש לי היום", "home", "nav", A], ["מה יש לי מחר", "home", "nav", A], ["יומן", "home", "nav", A],
  ["פרופיל", "home", "nav", P], ["הפרטים שלי", "home", "nav", P], ["תפתח את הפרופיל", "home", "nav", P], ["בית", "customers", "nav", H], ["דף הבית", "profile", "nav", H],
  ["מה המצב אצל דנה?", "home", "lookup"], ["תראה לי את ההיסטוריה של דנה כהן", "home", "lookup"], ["כמה גביתי מדנה השנה?", "customers", "lookup"], ["מה עשיתי אצל משה בפעם הקודמת?", "home", "lookup"],
  ["אני מאחר ברבע שעה", "home", "reschedule"], ["קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567", "home", "profile"],
  ["פתח עבודה: דנה כהן, נזילה", "home", "propose", "דנה כהן, נזילה"], ["תפתח עבודה חדשה דנה כהן נזילה בכיור", "home", "propose", "דנה כהן נזילה בכיור"],
  ["קבע אבחון לאלדד ביום שלישי בעשר", "home", "visit", "קבע אבחון לאלדד ביום שלישי בעשר"], ["תקבע ביקור עבודה לדנה כהן מחר בשמונה", "customer", "visit", "תקבע ביקור עבודה לדנה כהן מחר בשמונה"],
  ["פתח עבודה", "home", "ask"], ["דנה כהן, נזילה מתחת לכיור, הרצל 10, אבוא מחר בעשר, מאה ועוד מע\"מ", "home", "propose"],
  ["נזילה", "home", "ask"], ["", "home", "ask"], ["בלה בלה", "home", "lookup"],
  ["אמנון לחמי", "home", "lookup"], ["מה עם אמנון?", "home", "lookup"], ["תביא לי את הלקוח לחמי", "home", "lookup"], ["מה קורה אצל אמנון לחמי", "home", "lookup"], ["הלקוח מהגפן 5", "home", "lookup"], ["050-1234567", "home", "lookup"],
  ["לקוח רונית אברהם נזילה בברז הרצל 10 אבוא מחר בעשר", "home", "propose"], ["הלקוחות של דנה כהן בבקשה", "home", "propose"],
];
let bad = 0;
for (const [phrase, page, kind, want] of WANT) {
  const r = routeText(phrase, page);
  const got = r.kind === "nav" ? r.url : r.kind === "lookup" || r.kind === "propose" || r.kind === "visit" ? r.text : "";
  const ok = r.kind === kind && (want === undefined || got === want || (kind === "propose" && want === got));
  if (!ok && !(want === undefined && r.kind === kind)) { bad++; console.log("FAIL", JSON.stringify(phrase), page, "->", JSON.stringify(r), "wanted", kind, want); }
}
if (routeText("בלה", "home").question !== CAN_DO) { bad++; console.log("FAIL: the question lists what can be said"); }
console.log(`${WANT.length} phrases, ${bad} failed`);
process.exit(bad ? 1 : 0);
