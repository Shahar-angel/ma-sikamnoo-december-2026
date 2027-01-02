// The customers screen's quick search, without the DOM (tests/find.test.mjs): name, phone digits, address and job title, also in the middle of a word,
// best matches first. Forgiving the way speech is: a Hebrew prefix ("מרעננה"), a wrong final letter, and the words around the name ("תמצא לי את").
const FINAL = { "ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ" };
export const plain = (s) => String(s || "").toLowerCase().replace(/[֑-ׇ'"׳״]/g, "").replace(/[^0-9a-zא-ת]+/g, " ").replace(/[ךםןףץ]/g, (c) => FINAL[c]).trim();
const digits = (s) => String(s || "").replace(/\D/g, "").replace(/^972/, "0");
const AROUND = new Set("תמצא תמצאי מצא חפש חפשי תחפש תחפשי תראה תראי הראה תפתח תפתחי פתח לי את של אצל הלקוח הלקוחה לקוח לקוחה בבקשה".split(" ").map(plain));

// the ways a word may start with prefixes: "ומרעננה" -> "מרעננה", "רעננה"
const bare = (w) => [1, 2].filter((n) => w.length - n >= 2 && [...w.slice(0, n)].every((c) => "והמבלשכ".includes(c))).map((n) => w.slice(n));

// how well one typed word fits a customer: a name beats a job, a job beats an address; the start of a word beats its middle
function score(c, w, wordStartOnly) {
  let best = 0;
  for (const [text, weight] of [[c.name, 8], [c.titles, 4], [c.address, 2]]) {
    const i = ` ${text}`.indexOf(` ${w}`);
    if (i >= 0) best = Math.max(best, weight + (i === 0 ? 3 : 1));
    else if (!wordStartOnly && text.includes(w)) best = Math.max(best, weight);
  }
  if (/^\d+$/.test(w) && w.length >= 2 && c.phone.includes(w)) best = Math.max(best, 6);
  return best;
}

export function find(items, query) {
  let q = String(query || "");
  if (/^[\d\s()+-]+$/.test(q.trim())) q = digits(q); // a phone number typed with dashes or spaces
  let words = plain(q).split(" ").filter(Boolean);
  const meant = words.filter((w) => !AROUND.has(w));
  if (meant.length) words = meant;
  if (!words.length) return [];
  const all = items.map((item) => ({ item, name: plain(item.full_name), titles: plain([item.title, ...(item.titles || [])].join(" ")), address: plain(item.address), phone: digits(item.phone) }));
  // a word nobody has as it is, is tried without its prefix, and then only at the start of a word
  const forms = words.map((w) => (all.some((c) => score(c, w)) ? { list: [w], start: false } : { list: bare(w), start: true }));
  return all.map((c) => {
    const each = forms.map((f) => Math.max(0, ...f.list.map((w) => score(c, w, f.start))));
    return { c, total: each.every(Boolean) ? each.reduce((a, b) => a + b, 0) : 0 };
  }).filter((x) => x.total).sort((a, b) => b.total - a.total || a.c.item.full_name.localeCompare(b.c.item.full_name, "he")).map((x) => x.c.item);
}
