import type { BadgeKind, BadgeState, EntryView } from "./types";

/** Needs the user: a question, or a fill that did not stick. */
export const isNeeds = (e: EntryView): boolean => e.owner !== "user" && !e.skipped && (e.status === "question" || e.status === "failed");
/** What Fill selected writes: ticked fields with a value, never the user's nor (unasked) the site's. */
export const fillable = (e: EntryView): boolean => e.selected && !e.skipped && e.value !== undefined
  && (e.status === "suggested" || e.status === "failed") && (e.owner === "none" || e.owner === "extension");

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

/** A field choose-fields mode puts a tick on (spec §6.3): as the panel's group tick — not the user's, not one left as it
 *  was, not a question, not a file. */
export const tickable = (e: EntryView): boolean => e.owner !== "user" && e.status !== "left" && e.kind !== "file" && e.status !== "question";

export function badgeStateOf(e: EntryView): BadgeState {
  const s: BadgeState = { id: e.id, sig: e.sig, state: badgeKindOf(e), label: e.label, kind: e.kind, selected: e.selected && !e.skipped };
  for (const k of ["value", "source", "reason", "question", "error", "leftWhy"] as const) {
    if (e[k] !== undefined) (s as unknown as Record<string, unknown>)[k] = e[k];
  }
  return s;
}
