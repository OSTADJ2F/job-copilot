import type { PanelCommand, ResumeView } from "../shared/types";

/*
 * The panel's résumé section: "Résumé: N changes [compare]" once the tailored résumé is ready; progress while it is
 * made (on Workday's "Autofill with Resume" step, a request to wait for it); and when it failed, why, with Retry and
 * Use original résumé. Then what the page's résumé field got. Compare lists each edit as old → new with its reason
 * and a Revert button; reverted edits are greyed. Résumé text and errors come from the user's file, Claude and the
 * helper: everything goes in through textContent. Which jobs have compare open is kept here across re-renders.
 */

const open = new Set<number>();

/** Opens or closes the job's compare list. */
export function setOpen(jobId: number, on: boolean): void {
  if (on) open.add(jobId); else open.delete(jobId);
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function button(text: string, cls: string, onClick: () => void): HTMLButtonElement {
  const b = el("button", cls, text);
  b.addEventListener("click", onClick);
  return b;
}

/** Why tailoring did not finish, and what to do about it. */
function failure(r: ResumeView): HTMLElement {
  const p = el("p", "error");
  if (r.state === "interrupted") p.textContent = "Résumé: Tailoring stopped before it finished.";
  else if (r.code === "usage_limit") {
    p.textContent = `Résumé: ${r.error || "Claude usage limit reached"} — resets ${r.reset_at ?? "later"}`;
  } else if (r.code === "stale_map") {
    p.append("Résumé: your résumé map is out of date — run ", el("code", "", "jf resume-map"), ", then Retry.");
  } else p.textContent = `Résumé: ${r.error || "tailoring failed"}`;
  return p;
}

/** The compare list: each edit, old → new, its reason, and Revert (none for a reverted edit). */
function editList(r: ResumeView, tabId: number, send: (c: PanelCommand) => void): HTMLElement {
  if (!r.edits) return el("p", "status", "Loading the changes…");
  if (!r.edits.length) return el("p", "status", "No changes: this is your original résumé.");
  const ul = el("ul");
  for (const e of r.edits) {
    const li = el("li", e.reverted ? "reverted" : "");
    li.append(el("span", "old", e.old), " → ", el("span", "new", e.new));
    if (e.reason) li.append(el("span", "note", ` — ${e.reason}`));
    if (e.reverted) li.append(el("span", "note", " (reverted)"));
    else {
      const b = button(r.reverting === e.block_id ? "Reverting…" : "Revert", "link",
        () => send({ kind: "resume_revert", tabId, block_id: e.block_id }));
      b.disabled = !!r.reverting;
      li.append(" ", b);
    }
    if (r.revertError?.block_id === e.block_id) li.append(el("p", "error", r.revertError.message));
    ul.append(li);
  }
  return ul;
}

/** The section for the job's résumé; null before any tailoring. `send` goes to the background. Use original résumé
 *  is always offered; Retry only once tailoring failed. */
export function resumeSection(r: ResumeView, tabId: number, jobId: number, send: (c: PanelCommand) => void): HTMLElement | null {
  if (r.state === "none") return null;
  const box = el("section", "resume");
  const failed = r.state === "failed" || r.state === "interrupted";
  const original = button("Use original résumé", failed ? "save" : "link", () => send({ kind: "resume_original", tabId }));
  if (r.state === "running") {
    box.append(el("p", "status", r.autofillStep ? "Résumé: Wait for the tailored résumé before continuing"
      : "Résumé: Tailored résumé in progress…"));
  } else if (failed) {
    const actions = el("div", "actions");
    actions.append(button("Retry", "save", () => send({ kind: "resume_retry", tabId })), original);
    box.append(failure(r), actions);
  } else {
    const line = el("p", "");
    const list = el("div", "edits");
    const show = (): void => { list.replaceChildren(editList(r, tabId, send)); toggle.textContent = "hide"; };
    const toggle = button("compare", "link", () => {
      if (open.has(jobId)) {
        setOpen(jobId, false);
        list.replaceChildren();
        toggle.textContent = "compare";
      } else {
        setOpen(jobId, true);
        send({ kind: "resume_compare", tabId });
        show();
      }
    });
    line.append(`Résumé: ${r.changes} ${r.changes === 1 ? "change" : "changes"} `, toggle);
    box.append(line, list);
    if (open.has(jobId)) show();
  }
  if (r.attaching) box.append(el("p", "status", "Attaching the résumé…"));
  else if (r.attached) box.append(el("p", "note", r.original ? "Attached your original résumé" : `Attached ${r.attached}`));
  else if (r.removed) box.append(el("p", "error", "This site removed the file; attach it yourself"));
  if (r.otherJob) box.append(el("p", "error", "The résumé field holds the résumé tailored for another job"));
  if (r.attachError && !r.attaching) box.append(el("p", "error", `Couldn't attach it: ${r.attachError}`));
  if (!failed) box.append(original);
  return box;
}
