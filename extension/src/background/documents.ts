import type { AppJob, DocKind, DocView, DocsView, FilePart } from "../shared/types";

/*
 * The Documents dock in the background (spec §7.7): what the helper's `documents` says about the base résumé and,
 * per job, the tailored résumé and cover letter. The dock shows the tab's job, else the job the user pinned, else the
 * last job it showed (kept in chrome.storage.session), else the base résumé alone. A job whose documents are not
 * known yet is asked for once when it is first shown; resume_status, documents_changed, a cover letter reply, a link
 * and a (re)connect ask again (refresh). The bytes go to the panel in parts (`file`), the helper opens Explorer
 * (`reveal`). The tab's own state (in the form, a field to attach to) is added by the caller.
 */

export interface DocDeps {
  ask(type: string, payload: object): Promise<unknown>;
  job(tabId: number): AppJob | undefined;
  changed(): void;
  lastJob: { get(): Promise<number | undefined>; set(jobId: number): Promise<void> };
}

const UNKNOWN: DocView = { state: "unknown" };
const NONE: DocView = { state: "none" };
const STATES = new Set(["ready", "none", "running", "failed"]);

function docOf(v: unknown): DocView {
  const d = v as Partial<DocView> | null;
  if (!d || typeof d !== "object" || typeof d.state !== "string" || !STATES.has(d.state)) return UNKNOWN;
  const out: DocView = { state: d.state };
  for (const k of ["name", "path", "version", "note", "error"] as const) if (typeof d[k] === "string") out[k] = d[k];
  if (typeof d.bytes === "number") out.bytes = d.bytes;
  return out;
}

interface JobDocs { tailored: DocView; cover: DocView; title?: string; company?: string }

export class Documents {
  private base: DocView = UNKNOWN;
  private folder: string | undefined;
  private jobs = new Map<number, JobDocs>();
  private pinned: number | undefined;
  private last: number | undefined;
  /** Refreshes in flight, by job ("" for none); `again`: another was asked for meanwhile. */
  private inFlight = new Map<string, { again: boolean }>();
  /** Jobs a view asked for by itself, so a failing helper is not asked on every push. */
  private tried = new Set<string>();

  constructor(private deps: DocDeps) {
    void deps.lastJob.get().then((id) => {
      if (this.last === undefined && typeof id === "number") { this.last = id; deps.changed(); }
    }, () => { /* none kept */ });
  }

  /** What the dock shows for the tab (or for no tab). */
  view(tabId: number | undefined): DocsView {
    const own = tabId === undefined ? undefined : this.deps.job(tabId);
    const jobId = own?.job_id ?? this.pinned ?? this.last;
    const key = jobId === undefined ? "" : String(jobId);
    if ((jobId === undefined ? this.base === UNKNOWN : !this.jobs.has(jobId)) && !this.tried.has(key)) {
      this.tried.add(key);
      void this.refresh(jobId);
    }
    const out: DocsView = { base: this.base, tailored: NONE, cover: NONE };
    if (this.folder) out.folder = this.folder;
    if (jobId === undefined) return out;
    const j = this.jobs.get(jobId);
    Object.assign(out, { jobId, own: !!own, pinned: !own && this.pinned === jobId,
      tailored: j?.tailored ?? UNKNOWN, cover: j?.cover ?? UNKNOWN });
    const title = own?.title ?? j?.title, company = own?.company ?? j?.company;
    if (title) out.title = title;
    if (company) out.company = company;
    return out;
  }

  /** Asks the helper again for the base résumé and the job's documents (the base alone without a job). One request
   *  per job at a time; one asked for meanwhile runs after it. */
  async refresh(jobId?: number): Promise<void> {
    const key = jobId === undefined ? "" : String(jobId);
    const running = this.inFlight.get(key);
    if (running) { running.again = true; return; }
    const me = { again: false };
    this.inFlight.set(key, me);
    try {
      do {
        me.again = false;
        try {
          const r = (await this.deps.ask("documents", jobId === undefined ? {} : { job_id: jobId })) as
            { folder?: unknown; base?: unknown; tailored?: unknown; cover?: unknown } | null;
          this.base = docOf(r?.base);
          if (typeof r?.folder === "string") this.folder = r.folder;
          if (jobId !== undefined) {
            const old = this.jobs.get(jobId);
            this.jobs.set(jobId, { ...old, tailored: docOf(r?.tailored), cover: docOf(r?.cover) });
            if (this.last !== jobId) { this.last = jobId; void this.deps.lastJob.set(jobId).catch(() => {}); }
          }
          this.tried.delete(key);
          this.deps.changed();
        } catch { /* kept as it was; the next event or connect asks again */ }
      } while (me.again);
    } finally {
      this.inFlight.delete(key);
    }
  }

  /** Every job shown or kept, and the base: after a (re)connect or a documents_changed event. */
  refreshAll(tabJobs: number[]): void {
    this.tried.clear();
    const ids = new Set<number>(tabJobs);
    if (this.pinned !== undefined) ids.add(this.pinned);
    if (this.last !== undefined) ids.add(this.last);
    for (const id of this.jobs.keys()) if (ids.size < 8) ids.add(id);
    if (!ids.size) void this.refresh();
    for (const id of ids) void this.refresh(id);
  }

  /** The dock's job picker (or a Jobs row's Documents button): show this job's documents; null: the tab's own job
   *  again. */
  pin(jobId: number | null, label?: { title?: string; company?: string }): void {
    this.pinned = jobId ?? undefined;
    if (jobId !== null) {
      if (label) this.jobs.set(jobId, { tailored: UNKNOWN, cover: UNKNOWN, ...this.jobs.get(jobId), ...label });
      void this.refresh(jobId);
    }
    this.deps.changed();
  }

  /** One part of a file for the panel: the base résumé needs no job. */
  async filePart(which: DocKind, jobId: number | undefined, format: "pdf" | "docx", part: number): Promise<FilePart> {
    if (which !== "base" && jobId === undefined) throw new Error("no job for this document");
    return (await this.deps.ask("file", { which: which === "tailored" ? "resume" : which, part, format, original: false,
      ...(jobId === undefined ? {} : { job_id: jobId }) })) as FilePart;
  }

  /** Opens Explorer on the file; the helper finds its path. */
  async reveal(which: DocKind, jobId?: number): Promise<void> {
    await this.deps.ask("reveal", { which, ...(which === "base" || jobId === undefined ? {} : { job_id: jobId }) });
  }
}
