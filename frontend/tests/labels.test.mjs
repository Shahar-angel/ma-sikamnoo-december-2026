// every reminder kind the database allows has a Hebrew label on the reminders screen (a raw code such as "response" must never reach the UI)
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const mig = join(import.meta.dirname, "../../supabase/migrations");
const sql = readdirSync(mig).filter((f) => f.includes("reminders")).map((f) => readFileSync(join(mig, f), "utf8")).join("\n");
const kinds = /kind in \(('day_before'[^)]*)\)/.exec(sql)[1].match(/'([a-z_]+)'/g).map((x) => x.replaceAll("'", ""));
const js = readFileSync(join(import.meta.dirname, "../js/appointments.js"), "utf8");
const map = /const R_KIND = \{([^}]*)\}/.exec(js)[1];
for (const k of kinds) assert.ok(new RegExp(k + ": *\"[א-ת ]+\"").test(map), `reminder kind ${k} has a Hebrew label`);
console.log(`labels.test: ${kinds.length} reminder kinds labelled`);
