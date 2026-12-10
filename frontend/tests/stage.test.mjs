import assert from "node:assert/strict";
import { stageOf } from "../js/stage.js";

const ap = (kind, status = "confirmed") => ({ kind, status });
const cases = [
  [{ status: "open" }, 0, "nothing yet"],
  [{ status: "open", appts: [ap("diagnosis", "declined")] }, 0, "a declined visit does not count"],
  [{ status: "open", appts: [ap("diagnosis", "proposed")] }, 1, "diagnosis visit"],
  [{ status: "open", agreements: [{ status: "draft" }] }, 1, "estimate drafted"],
  [{ status: "awaiting_customer_approval", agreements: [{ status: "pending" }] }, 1, "estimate sent"],
  [{ status: "open", agreements: [{ status: "rejected" }] }, 0, "estimate declined: back to the start of the stage"],
  [{ status: "open", agreements: [{ status: "approved" }] }, 2, "estimate approved"],
  [{ status: "open", appts: [ap("diagnosis"), ap("work", "proposed")] }, 2, "work visit scheduled"],
  [{ status: "open", appts: [ap("work", "cancelled")] }, 0, "a cancelled work visit does not count"],
  [{ status: "in_progress" }, 2, "in progress"],
  [{ status: "completed", agreements: [{ status: "approved" }] }, 3, "completed"],
  [{ status: "closed" }, 3, "closed"],
];
for (const [input, want, what] of cases) assert.equal(stageOf(input), want, what);
console.log(`stage.test: ${cases.length} passed`);
