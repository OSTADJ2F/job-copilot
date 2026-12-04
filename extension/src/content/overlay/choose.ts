/*
 * Choose-fields mode (spec §6.3): every scanned field's badge becomes a tick box. A tick is the ledger's `selected`
 * (sent as select / unselect), so the page and the panel stay in step; the launcher shows how many are ticked.
 */
import type { BadgeState, IntentAction } from "../../shared/types";

const NOT_TICKED = new Set(["yours", "left", "ask", "skipped", "working"]);

/** A field that gets a tick box: as the panel's group tick, not the user's, not left, not a question, not a file; not one
 *  skipped (its badge includes it again) nor one being worked on. */
export const tickableBadge = (s: BadgeState): boolean => s.kind !== "file" && !NOT_TICKED.has(s.state);

/** How a tick box looks and what its click sends. */
export function tickOf(s: BadgeState): { glyph: string; kind: "tick-on" | "tick-off"; title: string; action: IntentAction } {
  return s.selected
    ? { glyph: "☑", kind: "tick-on", title: "Selected — click to leave it out", action: "unselect" }
    : { glyph: "☐", kind: "tick-off", title: "Not selected — click to select", action: "select" };
}

export const TICK_CSS = `.jc-tick-on { background: #0969da; border-color: #0969da; color: #fff; border-radius: 4px; }
.jc-tick-off { background: #fff; border-color: #0969da; color: #0969da; border-radius: 4px; }`;
