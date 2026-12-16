// The editable rows of an estimate or an addition: description, kind, amount; add a row, remove a row. What the AI proposed is only a first fill:
// the professional corrects it here (or re-records / retypes above and parses again) before anything is saved or sent.
import { el, setError } from "./dom.js";
import { micFor } from "./openform.js";

export const MONEY_RE = /^[0-9]{1,10}(\.[0-9]{1,2})?$/;
export const KINDS = [["part", "חלק"], ["labor", "עבודה"], ["other", "אחר"]];
export const amt = (v) => (MONEY_RE.test(v) && Number(v) > 0 ? Number(v).toFixed(2) : null);

// prefix: unique per sheet (ids). -> { node, read(): { items, errs, inputs }, focusFirst() }
export function itemsEditor(prefix, first = []) {
  const rows = [], list = el("div", { class: "items-edit" });
  const addBtn = el("button", { type: "button", class: "btn secondary", id: `${prefix}-add` }, "הוספת פריט");
  const add = (it = { kind: "part", description: "", amount: "" }) => {
    const k = `${prefix}${rows.length}${Math.random().toString(36).slice(2, 5)}`;
    const kind = el("select", { id: `${k}-kind` }, ...KINDS.map(([v, x]) => el("option", { value: v, ...(v === it.kind ? { selected: true } : {}) }, x)));
    const desc = el("input", { id: `${k}-desc`, type: "text", maxlength: 200, autocomplete: "off", value: it.description || "" });
    const amount = el("input", { id: `${k}-amt`, type: "text", inputmode: "decimal", dir: "ltr", maxlength: 13, autocomplete: "off", value: it.amount ?? "" });
    const rm = el("button", { type: "button", class: "btn secondary" }, "הסרת פריט");
    const f = (i, l, kind) => el("div", { class: "field" }, el("label", { for: i.id }, l), i, kind ? micFor(i, l, kind) : null, el("span", { class: "error", id: i.id + "-err" }));
    const box = el("fieldset", { class: "choices item-edit" }, el("legend", {}, "פריט"), f(kind, "סוג"), f(desc, "תיאור", "text"), f(amount, "סכום ב-₪ לפני מע\"מ (ריק = עוד לא ידוע)", "amount"), rm);
    const r = { kind, desc, amount, box }; rows.push(r); list.append(box);
    rm.addEventListener("click", () => { rows.splice(rows.indexOf(r), 1); box.remove(); addBtn.focus(); });
  };
  addBtn.addEventListener("click", () => { add(); rows.at(-1).desc.focus(); });
  for (const it of first) add(it);
  return {
    node: el("div", {}, el("h3", {}, "פריטים ומחירים"), list, addBtn),
    focusFirst: () => (rows[0]?.desc || addBtn).focus(),
    inputs: () => rows.flatMap((r) => [r.desc, r.amount]),
    raw: () => rows.map((r) => ({ kind: r.kind.value, description: r.desc.value, amount: r.amount.value })), // unchecked, for a draft
    // an empty row is skipped; a row with an amount and no description, or a bad amount, is a linked error
    read() {
      const errs = [], items = [];
      for (const r of rows) {
        setError(r.desc, ""); setError(r.amount, "");
        const dsc = r.desc.value.trim(), a = r.amount.value.trim().replace(",", ".");
        if (!dsc && !a) continue;
        if (!dsc) errs.push({ input: r.desc, message: "יש להזין תיאור לפריט" });
        else if (a && !amt(a)) errs.push({ input: r.amount, message: "יש להזין סכום תקין, למשל 120 או 120.50" });
        else items.push({ kind: r.kind.value, description: dsc, amount: a ? amt(a) : null });
      }
      if (!items.length && !errs.length) errs.push({ input: rows[0]?.desc || addBtn, message: "יש להוסיף לפחות פריט אחד" });
      return { items, errs };
    },
  };
}
