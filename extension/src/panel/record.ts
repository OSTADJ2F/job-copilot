import type { AppJob, PanelCommand, RecordView } from "../shared/types";
import { APPLIED_STATUSES, OPEN_STATUSES } from "../shared/status";

/*
 * The panel's application record, for the job it shows: "Applied ✓" once the job's status is applied or later (a
 * confirmation page, or Mark applied), else the Mark applied button, the manual fallback when the extension did not see
 * a confirmation, only while the job is saved or applying. `note` says why a job was left as it is (it was closed, say);
 * `error` why neither way worked. All text goes in through textContent.
 */

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

export function recordSection(job: AppJob, rec: RecordView | undefined, tabId: number, send: (c: PanelCommand) => void): HTMLElement {
  const box = el("section", "record");
  if (rec?.applied || APPLIED_STATUSES.includes(job.status ?? "")) {
    box.append(el("p", "applied", "Applied ✓"));
    return box;
  }
  if (rec?.checking) box.append(el("p", "status", "Checking whether the application went through…"));
  if (rec?.note) box.append(el("p", "notice", rec.note));
  if (rec?.error) box.append(el("p", "error", `Couldn't record the application: ${rec.error}`));
  if (OPEN_STATUSES.includes(job.status ?? "") && !rec?.note) {
    const mark = el("button", "save", rec?.marking ? "Marking…" : "Mark applied");
    mark.disabled = !!rec?.marking;
    mark.addEventListener("click", () => send({ kind: "mark_applied", tabId, job_id: job.job_id }));
    box.append(mark);
  }
  return box;
}
