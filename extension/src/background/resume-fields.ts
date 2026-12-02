import type { AppView, AttachReply, Field } from "../shared/types";

/*
 * Which field gets the résumé, and how fields put back after a site's résumé parser show in the panel's view
 * (used by resume.ts).
 */

/** A label that names a résumé or CV. */
export const RESUME = /r[eé]sum[eé]|\bcv\b|curriculum/i;
const COVER = /cover\s*letter/i;
export const RESTORED = "restored after the site read your résumé";

/** The résumé field: a file field whose label or accept names a résumé or CV, else the only file field; never one
 *  labelled cover letter alone (one upload for "Resume/CV or Cover Letter" takes the résumé). */
export function resumeFieldOf(fields: Field[]): Field | undefined {
  const files = fields.filter((f) => f.kind === "file");
  const allowed = files.filter((f) => !COVER.test(f.label) || RESUME.test(f.label));
  return allowed.find((f) => RESUME.test(f.label) || RESUME.test(f.accept ?? ""))
    ?? (files.length === 1 ? allowed[0] : undefined);
}

/** The view once fields were put back after a résumé parser: back ones amber (RESTORED, after the reason an amber
 *  one had), ones that would not go back red; each moves out of the list and count it was in. */
export function markRestored(view: AppView, frame: number, restored: AttachReply["restored"], fields: Field[]): AppView {
  const labels = new Map(fields.map((f) => [f.id, f.label || f.id]));
  let { amber, red } = view;
  const counts = view.counts && { ...view.counts };
  for (const r of restored) {
    const inAmber = amber.some((a) => a.id === r.id);
    if (r.ok && inAmber) {
      amber = amber.map((a) => a.id !== r.id || a.reason.includes(RESTORED) ? a
        : { ...a, reason: a.reason ? `${a.reason}; ${RESTORED}` : RESTORED });
      continue;
    }
    const was = inAmber ? "amber" : red.some((x) => x.id === r.id) ? "red" : "filled";
    amber = amber.filter((a) => a.id !== r.id);
    red = red.filter((x) => x.id !== r.id);
    const at = { id: r.id, frame, label: labels.get(r.id) ?? r.id };
    if (r.ok) amber = [...amber, { ...at, reason: RESTORED }];
    else red = [...red, { ...at, why: r.error ?? "value did not stick" }];
    if (counts) {
      counts[was] = Math.max(0, counts[was] - 1);
      counts[r.ok ? "amber" : "red"]++;
    }
  }
  return { ...view, amber, red, ...(counts ? { counts } : {}) };
}
