import type { JobRow } from "../shared/types";
import { OPEN_STATUSES, OUTCOME_MOVES } from "../shared/status";

/*
 * The My jobs view and the Change picker (spec §6.8, §6.5). Every row's text comes from the helper (and so from web
 * pages): it goes in through textContent, never innerHTML, and a link only when it is http(s).
 * My jobs: each job with its status, Mark applied for a saved or applying job (the helper's mark_applied, which records
 * the application, never a status change), an outcome button for each move an applied job's status allows, and a note
 * box whose draft is kept in `drafts` while the panel redraws.
 */

export interface JobsState {
  rows?: JobRow[];
  error?: string;
  /** Jobs with an update in flight, and the refusal of the last update of a job. */
  busy: Set<number>;
  failed: Map<number, string>;
  /** The unsent text of each job's note box. */
  drafts: Map<number, string>;
}

export interface JobsActions {
  update(jobId: number, change: { status?: string; note?: string }): void;
  /** Mark applied, for a saved or applying job. */
  markApplied(jobId: number, key: string): void;
  reload(): void;
}

export const newJobsState = (): JobsState => ({ busy: new Set(), failed: new Map(), drafts: new Map() });

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

const cap = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

/** The outcomes a job of this status can move to. */
export const outcomesFor = (status: string): readonly string[] => OUTCOME_MOVES[status] ?? [];

const web = (url: string | null): string | null => (url && /^https?:\/\//i.test(url) ? url : null);

function appliedOn(at: string | null): string {
  const d = at ? new Date(at) : null;
  return d && !Number.isNaN(d.getTime()) ? ` · applied ${d.toLocaleDateString()}` : "";
}

function row(job: JobRow, s: JobsState, act: JobsActions): HTMLElement {
  const li = el("li", "job");
  const busy = s.busy.has(job.id);
  li.append(el("b", "", `${job.company} — ${job.title}`));
  li.append(el("p", "meta", `${job.status}${appliedOn(job.applied_at)}`));
  const href = web(job.url);
  if (href) {
    const a = el("a", "link", "Open posting");
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    li.append(a);
  }
  const moves = outcomesFor(job.status);
  const open = OPEN_STATUSES.includes(job.status);
  if (moves.length || open) {
    const box = el("div", "actions");
    const button = (text: string, go: () => void): void => {
      const b = el("button", "save", text);
      b.disabled = busy;
      b.addEventListener("click", go);
      box.append(b);
    };
    if (open) button("Mark applied", () => act.markApplied(job.id, job.key));
    for (const to of moves) button(cap(to), () => act.update(job.id, { status: to }));
    li.append(box);
  }
  const note = el("textarea", "note-box");
  note.rows = 2;
  note.placeholder = "Add a note";
  note.value = s.drafts.get(job.id) ?? "";
  note.disabled = busy;
  note.addEventListener("input", () => s.drafts.set(job.id, note.value));
  const add = el("button", "save", "Add note");
  add.disabled = busy;
  add.addEventListener("click", () => {
    const text = note.value.trim();
    if (text) act.update(job.id, { note: text });
  });
  li.append(note, add);
  const why = s.failed.get(job.id);
  if (why) li.append(el("p", "error", why));
  return li;
}

export function jobsSection(s: JobsState, act: JobsActions): HTMLElement {
  const box = el("section", "jobs");
  box.append(el("h2", "", "My jobs"));
  if (s.error) {
    box.append(el("p", "error", `Couldn't load your jobs: ${s.error}`));
    const retry = el("button", "link", "Try again");
    retry.addEventListener("click", () => act.reload());
    box.append(retry);
  } else if (!s.rows) {
    box.append(el("p", "status", "Loading…"));
  } else if (!s.rows.length) {
    box.append(el("p", "status", "No saved or applied jobs yet."));
  } else {
    const ul = el("ul", "");
    ul.append(...s.rows.map((j) => row(j, s, act)));
    box.append(ul);
  }
  return box;
}

/** The picker of Change: the saved and applying jobs other than the tab's own. */
export function changePicker(rows: JobRow[] | undefined, error: string | undefined, currentKey: string,
  pick: (key: string) => void, cancel: () => void): HTMLElement {
  const box = el("section", "picker");
  box.append(el("h2", "", "Apply for a different job"));
  const open = (rows ?? []).filter((j) => OPEN_STATUSES.includes(j.status) && j.key !== currentKey);
  if (error) {
    box.append(el("p", "error", `Couldn't load your jobs: ${error}`));
  } else if (!rows) {
    box.append(el("p", "status", "Loading…"));
  } else if (!open.length) {
    box.append(el("p", "status", "No other saved jobs."));
  } else {
    const ul = el("ul", "");
    for (const j of open) {
      const li = el("li", "");
      const b = el("button", "link", `${j.company} — ${j.title}`);
      b.addEventListener("click", () => pick(j.key));
      li.append(b, el("span", "note", ` (${j.status})`));
      ul.append(li);
    }
    box.append(ul);
  }
  const close = el("button", "link", "Cancel");
  close.addEventListener("click", cancel);
  box.append(close);
  return box;
}
