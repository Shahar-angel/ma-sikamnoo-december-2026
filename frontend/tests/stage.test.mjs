import assert from "node:assert/strict";
import { flowOf, stageOf } from "../js/stage.js";

const NOW = Date.parse("2026-12-12T10:00:00Z");
const ap = (kind, status = "confirmed", at = "2026-12-20T09:00:00Z") => ({ kind, status, starts_at: at });
const past = "2026-12-01T09:00:00Z";
// [input, key, stages, what]
const cases = [
  // with a diagnosis visit: 5 stages
  [{ status: "open" }, "inquiry", 5, "nothing yet, switch on"],
  [{ status: "open", appts: [ap("work", "proposed")], agreements: [{ status: "pending", created_at: "2026-12-12" }] }, "estimate", 4, "a work visit set in the opening call with the estimate out: the answer is awaited"],
  [{ status: "open", appts: [ap("work", "proposed")], agreements: [{ status: "draft", created_at: "2026-12-12" }] }, "estimate", 4, "a work visit and a draft estimate: sending it is next"],
  [{ status: "open", appts: [ap("work", "confirmed")] }, "work", 4, "a work visit and no estimate: the customer agreed by phone"],
  [{ status: "open", appts: [ap("diagnosis", "declined")] }, "inquiry", 5, "a declined visit does not count"],
  [{ status: "open", appts: [ap("diagnosis", "proposed")] }, "diagnosis", 5, "diagnosis visit ahead"],
  [{ status: "open", appts: [ap("diagnosis")], agreements: [{ status: "draft" }] }, "diagnosis", 5, "the estimate from the opening waits as a draft"],
  [{ status: "open", appts: [ap("diagnosis", "confirmed", past)] }, "estimate", 5, "the visit time has passed: the estimate is next"],
  [{ status: "awaiting_customer_approval", appts: [ap("diagnosis", "confirmed", past)], agreements: [{ status: "pending" }] }, "estimate", 5, "estimate sent"],
  [{ status: "open", appts: [ap("diagnosis", "confirmed", past)], agreements: [{ status: "rejected" }] }, "estimate", 5, "estimate declined: a new one"],
  [{ status: "open", appts: [ap("diagnosis", "confirmed", past)], agreements: [{ status: "approved" }] }, "work", 5, "estimate approved"],
  [{ status: "open", appts: [ap("diagnosis", "confirmed", past), ap("work", "proposed")] }, "work", 5, "work visit scheduled"],
  [{ status: "in_progress", appts: [ap("diagnosis", "confirmed", past)] }, "work", 5, "in progress"],
  [{ status: "completed", appts: [ap("diagnosis", "confirmed", past)], agreements: [{ status: "approved" }] }, "done", 5, "completed"],
  // G-08: the diagnosis stage ends only when the visit was confirmed and its time passed
  [{ status: "open", appts: [ap("diagnosis", "proposed", past)] }, "diagnosis", 5, "a past visit nobody answered stays in diagnosis"],
  [{ status: "open", appts: [ap("diagnosis", "change_requested", past)] }, "diagnosis", 5, "a past visit the customer asked to move stays in diagnosis"],
  [{ status: "open", appts: [ap("diagnosis", "confirmed")] }, "diagnosis", 5, "a confirmed future visit"],
  // G-23: a draft estimate means the diagnosis was skipped: 4 stages, and sending it is the next step
  [{ status: "open", agreements: [{ status: "draft" }] }, "inquiry", 4, "switch on, draft estimate, no visit: 4 stages"],
  // without: 4 stages
  [{ status: "open", diag: false }, "inquiry", 4, "switch off, nothing yet"],
  [{ status: "open", diag: false, agreements: [{ status: "draft" }] }, "inquiry", 4, "switch off: the draft estimate is sent right after the opening"],
  [{ status: "awaiting_customer_approval", diag: false, agreements: [{ status: "pending" }] }, "estimate", 4, "switch off, estimate sent"],
  [{ status: "open", diag: false, agreements: [{ status: "rejected" }] }, "estimate", 4, "switch off, declined"],
  [{ status: "open", diag: false, agreements: [{ status: "approved" }] }, "work", 4, "switch off, approved"],
  [{ status: "open", diag: false, appts: [ap("work", "proposed")] }, "work", 4, "switch off, work visit"],
  [{ status: "open", diag: false, appts: [ap("work", "cancelled")] }, "inquiry", 4, "a cancelled work visit does not count"],
  [{ status: "in_progress", diag: false }, "work", 4, "in progress"],
  [{ status: "closed", diag: false }, "done", 4, "closed"],
  // switch on but the job skipped the diagnosis
  [{ status: "awaiting_customer_approval", agreements: [{ status: "pending" }] }, "estimate", 4, "switch on, estimate sent with no diagnosis visit: 4 stages"],
  [{ status: "open", appts: [ap("work", "proposed")] }, "work", 4, "switch on, a work visit and no diagnosis: 4 stages"],
  // switch turned off after a diagnosis visit was set: the job keeps its own reality
  [{ status: "open", diag: false, appts: [ap("diagnosis")] }, "diagnosis", 5, "a diagnosis visit that exists keeps its stage"],
  // a superseded estimate never counts
  [{ status: "open", diag: false, agreements: [{ status: "superseded", created_at: "2026-12-02" }] }, "inquiry", 4, "superseded"],
  [{ status: "open", diag: false, agreements: [{ status: "pending", created_at: "2026-12-02" }, { status: "draft", created_at: "2026-12-03" }] }, "inquiry", 4, "the newest estimate decides"],
];
for (const [input, key, n, what] of cases) {
  const f = flowOf({ now: NOW, ...input });
  assert.equal(f.key, key, what);
  assert.equal(f.keys.length, n, what + " (stages)");
  assert.equal(f.names.length, n);
  assert.equal(f.keys[f.index], key);
}
assert.deepEqual(flowOf({ status: "open", now: NOW }).names, ["פנייה", "אבחון", "הצעה", "עבודה", "סיום"]);
assert.deepEqual(flowOf({ status: "open", diag: false, now: NOW }).names, ["פנייה", "הצעה", "עבודה", "סיום"]);
assert.equal(stageOf({ status: "completed" }), 4);
console.log(`stage.test: ${cases.length + 3} passed`);
// G-23: the draft estimate means "diagnosis skipped": the panel offers the estimate first and still lets a visit be set
assert.equal(flowOf({ status: "open", agreements: [{ status: "draft" }], now: NOW }).skipped, true);
assert.equal(flowOf({ status: "open", now: NOW }).skipped, false);
assert.equal(flowOf({ status: "open", diag: false, agreements: [{ status: "draft" }], now: NOW }).skipped, false);

// The same cases the server's copy of the stage logic is tested against (backend/app/services/agent/flow.py, backend/tests/test_agent.py)
const shared = JSON.parse((await import("node:fs")).readFileSync(new URL("./fixtures/stage_cases.json", import.meta.url), "utf8"));
for (const [status, i, j, diag, stage, has] of shared.cases) {
  const { key: gotStage, diag: gotDiag } = flowOf({ status, appts: shared.appts[i], agreements: shared.agreements[j], diag, now: Date.parse(shared.now) });
  assert.deepEqual([gotStage, gotDiag], [stage, has], `shared case ${status} ${i} ${j} ${diag}`);
}
console.log(`shared stage cases ok: ${shared.cases.length}`);
