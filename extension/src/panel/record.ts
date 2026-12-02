import type { PanelCommand, RecordView } from "../shared/types";

/*
 * The panel's application record: "Applied ✓" once the job is applied (a confirmation page, or Mark applied), else the
 * Mark applied button, the manual fallback when the extension did not see a confirmation. `note` says why a job
 * was left as it is (it was closed, say); `error` why neither way worked. All text goes in through textContent.
 */

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

export function recordSection(rec: RecordView | undefined, tabId: number, send: (c: PanelCommand) => void): HTMLElement {
  const box = el("section", "record");
  if (rec?.applied) {
    box.append(el("p", "applied", "Applied ✓"));
    return box;
  }
  if (rec?.checking) box.append(el("p", "status", "Checking whether the application went through…"));
  if (rec?.note) box.append(el("p", "notice", rec.note));
  if (rec?.error) box.append(el("p", "error", `Couldn't record the application: ${rec.error}`));
  if (!rec?.note) {
    const mark = el("button", "save", rec?.marking ? "Marking…" : "Mark applied");
    mark.disabled = !!rec?.marking;
    mark.addEventListener("click", () => send({ kind: "mark_applied", tabId }));
    box.append(mark);
  }
  return box;
}
