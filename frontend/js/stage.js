// The four stages of a job on the customer card, and the one function that decides which one it is in.
export const STAGES = ["פנייה", "אבחון והצעה", "טיפול", "סיום"];

// work: { status } of the current job; appts: its appointments; agreements: its price estimates. -> index into STAGES.
// finished -> 3. A work visit, a job in progress or an approved estimate -> 2. A diagnosis visit or an estimate that is drafted or sent -> 1. Otherwise 0.
export function stageOf({ status, appts = [], agreements = [] }) {
  if (status === "completed" || status === "closed") return 3;
  const live = appts.filter((a) => a.status !== "cancelled" && a.status !== "declined");
  if (status === "in_progress" || live.some((a) => a.kind === "work") || agreements.some((a) => a.status === "approved")) return 2;
  if (live.some((a) => a.kind === "diagnosis") || agreements.some((a) => a.status === "draft" || a.status === "pending")) return 1;
  return 0;
}
