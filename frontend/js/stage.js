// The stages of a job and the one function that decides which one it is in.
// With a diagnosis visit: פנייה, אבחון, הצעה, עבודה, סיום (5). Without: פנייה, הצעה, עבודה, סיום (4).
export const STAGE_NAMES = { inquiry: "פנייה", diagnosis: "אבחון", estimate: "הצעה", work: "עבודה", done: "סיום" };
export const FLOW_DIAG = ["inquiry", "diagnosis", "estimate", "work", "done"];
export const FLOW_PLAIN = ["inquiry", "estimate", "work", "done"];

// the latest estimate that still counts (a superseded or cancelled one never does); an approved one wins
export const latestEstimate = (ags) => ags.find((a) => a.status === "approved") || [...ags].filter((a) => a.status !== "superseded" && a.status !== "cancelled").sort((x, y) => Date.parse(y.created_at || 0) - Date.parse(x.created_at || 0))[0] || null;

// diag: the profile switch. -> { keys, key, index, diag, names }
// A job HAS a diagnosis stage when a diagnosis visit exists, or when the switch is on and nothing later has happened (a work visit, a draft or sent estimate, work in progress):
// a draft estimate means the diagnosis was skipped. The diagnosis stage ends only when the visit was CONFIRMED and its time has passed; a visit nobody answered stays here.
export function flowOf({ status, appts = [], agreements = [], diag = true, now = Date.now() }) {
  const live = appts.filter((a) => a.status !== "cancelled" && a.status !== "declined");
  const d = live.filter((a) => a.kind === "diagnosis").sort((x, y) => Date.parse(x.starts_at) - Date.parse(y.starts_at));
  const ag = latestEstimate(agreements);
  const workVisit = live.some((a) => a.kind === "work");
  const sent = ag?.status === "pending" || ag?.status === "rejected"; // the estimate is out (or was declined: a new one is due)
  const open = sent || ag?.status === "draft"; // an estimate that still has to be answered or sent: a visit set in advance does not start the work
  const working = status === "in_progress" || ag?.status === "approved" || (workVisit && !open);
  const uses = d.length > 0 || (diag && !working && !open && !workVisit);
  const keys = uses ? FLOW_DIAG : FLOW_PLAIN;
  let key = "inquiry";
  if (status === "completed" || status === "closed") key = "done";
  else if (working) key = "work";
  else if (sent || (open && workVisit)) key = "estimate";
  else if (uses && d.length) key = d.some((a) => Date.parse(a.starts_at) > now || a.status !== "confirmed") ? "diagnosis" : "estimate"; // held and confirmed: the estimate is next; unanswered or moved: still waiting
  return { keys, key, index: keys.indexOf(key), diag: uses, skipped: diag && !uses && key === "inquiry" && ag?.status === "draft", names: keys.map((k) => STAGE_NAMES[k]) };
}

export const stageOf = (input) => flowOf(input).index;

// ONE scheduling action: the kind of the visit, its button and its message follow the stage. Before the estimate (and with a diagnosis stage): a diagnosis visit; otherwise a visit for the work.
export const visitKindFor = (flow) => (flow.diag && (flow.key === "inquiry" || flow.key === "diagnosis") ? "diagnosis" : "work");
export const VISIT_BUTTON = { diagnosis: "קביעת ביקור אבחון", work: "קביעת מועד לעבודה" };
