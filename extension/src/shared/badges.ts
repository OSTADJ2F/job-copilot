import type { BadgeKind, BadgeState, EntryView } from "./types";

/** What a field's badge shows for its ledger entry (spec §6.1). The user's own value comes first, then a skip; a
 *  value stated in the profile, answers or résumé is green, one inferred or drafted amber. */
export function badgeKindOf(e: EntryView): BadgeKind {
  if (e.owner === "user") return "yours";
  if (e.skipped) return "skipped";
  switch (e.status) {
    case "left": return "left";
    case "suggesting": case "filling": return "working";
    case "failed": return "failed";
    case "question": return "ask";
    case "filled": return e.source === "inferred" || e.source === "drafted" ? "inferred" : "filled";
    case "suggested": return e.value === undefined ? "idle" : "ready";
    default: return "idle";
  }
}

export function badgeStateOf(e: EntryView): BadgeState {
  const s: BadgeState = { id: e.id, sig: e.sig, state: badgeKindOf(e), label: e.label, kind: e.kind };
  for (const k of ["value", "source", "reason", "question", "error", "leftWhy"] as const) {
    if (e[k] !== undefined) (s as unknown as Record<string, unknown>)[k] = e[k];
  }
  return s;
}
