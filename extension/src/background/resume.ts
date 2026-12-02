import type {
  AppJob, AppView, AttachCommand, AttachReply, Field, FilePart, FileReply, FileRequest, FormMessage, FrameCommand,
  ResumeEdit, ResumeView,
} from "../shared/types";
import { toTabError, unionFields } from "./session";

/*
 * The tailored résumé in the background (spec §6.3 step 1). Per job: its state, asked once of the helper
 * (resume_diff) when a form with a résumé field is about to be planned and followed from then on through the
 * helper's resume_status events, and its edits once the panel asks to compare. Per tab: what its résumé field got.
 * On a form page:
 * - ready when a plan is about to be made: the résumé is attached first, the page settles (a site's parser fills
 *   fields from it), and the plan is made from the frame's fields as they are then (the parser's values included);
 * - not ready: the plan goes ahead at once and the résumé field is outlined red. When resume_status says ready, the
 *   frame showing the tab's résumé field (in the document it shows now) attaches it and puts back what the parser
 *   overwrote. Every later ready (a revert, a retry) attaches the new file again.
 * A field already holding a file is never given one by itself; a field the user picked a file for is refused by
 * the frame unless the user asked (Use original résumé).
 * The résumé field: a file field whose label or accept names a résumé or CV, else the only file field; never one
 * labelled cover letter. Everything outside comes in through ResumeDeps, so this runs in tests.
 */

const RESUME = /r[eé]sum[eé]|\bcv\b|curriculum/i;
const COVER = /cover\s*letter/i;
const STATES = new Set<string>(["none", "running", "ready", "failed", "interrupted"]);
export const RESTORED = "restored after the site read your résumé";

/** The helper's resume_status event, or a resume_diff / prepare / resume_revert reply. */
export interface ResumeStatus {
  job_id?: number; state?: string; changes?: number; error?: string; code?: string; reset_at?: string; edits?: ResumeEdit[];
}

export interface ResumeDeps {
  ask(type: string, payload: object): Promise<unknown>;
  /** A command to one frame of the tab: its reply, or null when the frame is gone. */
  send(tabId: number, frameId: number, cmd: FrameCommand): Promise<unknown>;
  /** The tab's job and each of its frames' forms (AppSessions). */
  job(tabId: number): AppJob | undefined;
  frames(tabId: number): Map<number, FormMessage> | undefined;
  /** Changes the tab's application view (AppSessions.amend). */
  amend(tabId: number, fn: (view: AppView) => AppView): void;
  /** Some tab's view changed. */
  changed(): void;
}

type JobPart = Pick<ResumeView, "state" | "changes" | "error" | "code" | "reset_at" | "edits" | "reverting" | "revertError">;
interface TabPart {
  /** The job whose résumé this tab's form gets: set once a plan is about to be made. */
  armed?: number;
  /** "<frame>:<doc>" the résumé was last attached in. */
  attachedIn?: string;
  attaching?: boolean;
  attached?: string;
  original?: boolean;
  attachError?: string;
}
type AttachOptions = Pick<AttachCommand, "original" | "restore" | "snapshot" | "force">;

export function resumeFieldOf(fields: Field[]): Field | undefined {
  const files = fields.filter((f) => f.kind === "file");
  const allowed = files.filter((f) => !COVER.test(f.label));
  return allowed.find((f) => RESUME.test(f.label) || RESUME.test(f.accept ?? ""))
    ?? (files.length === 1 ? allowed[0] : undefined);
}

/** The view once fields were put back after a résumé parser: back ones amber (RESTORED), ones that would not go
 *  back red; each moves out of the list and count it was in. */
export function markRestored(view: AppView, frame: number, restored: AttachReply["restored"], fields: Field[]): AppView {
  const labels = new Map(fields.map((f) => [f.id, f.label || f.id]));
  let { amber, red } = view;
  const counts = view.counts && { ...view.counts };
  for (const r of restored) {
    const was = amber.some((a) => a.id === r.id) ? "amber" : red.some((x) => x.id === r.id) ? "red" : "filled";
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

/** An error's message without its "code: " prefix (RequestTracker adds it). */
function message(e: unknown): string {
  const t = toTabError(e);
  return t.message.startsWith(`${t.code}: `) ? t.message.slice(t.code.length + 2) : t.message;
}

const defined = <T extends object>(o: T): T =>
  Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined)) as T;

export class Resumes {
  private jobs = new Map<number, JobPart>();
  private tabs = new Map<number, TabPart>();
  /** Per job, the statuses heard so far: a reply asked for before the latest one never overwrites it. */
  private heard = new Map<number, number>();

  constructor(private readonly deps: ResumeDeps) {}

  /** The tab's view with its job's résumé, once that is known. */
  decorate(tabId: number, view: AppView | null): AppView | null {
    const job = view?.job ? this.jobs.get(view.job.job_id) : undefined;
    if (!view || !job) return view;
    const tab = this.tabs.get(tabId) ?? {};
    const autofill = [...(this.deps.frames(tabId)?.values() ?? [])].some((m) => m.autofill);
    return { ...view, resume: defined<ResumeView>({ ...job, attaching: tab.attaching || undefined, attached: tab.attached,
      original: tab.original || undefined, attachError: tab.attachError, autofillStep: autofill || undefined }) };
  }

  remove(tabId: number): void {
    this.tabs.delete(tabId);
  }

  /** The helper's resume_status event. Ready: each tab applying for the job gets the new file. */
  onStatus(ev: ResumeStatus): void {
    const jobId = ev.job_id;
    if (typeof jobId !== "number") return;
    this.heard.set(jobId, (this.heard.get(jobId) ?? 0) + 1);
    const before = this.jobs.get(jobId);
    this.update(jobId, ev);
    if (ev.state !== "ready") return;
    if (before?.edits) void this.loadEdits(jobId);   // the compare list shows the new edits
    this.ready(jobId);
  }

  /** Before the tab's plan: attaches the résumé when it is ready and the résumé field has no file yet, and gives
   *  the plan that frame's fields as they are afterwards; else outlines the field red. Never throws. */
  async beforePlan(tabId: number, job: AppJob, frames: Map<number, FormMessage>): Promise<void> {
    try {
      this.tab(tabId).armed = job.job_id;
      const field = resumeFieldOf(unionFields(frames));
      if (!field) return;
      const state = (await this.known(job.job_id))?.state;
      const doc = frames.get(field.frame)?.doc;
      if (doc === undefined) return;
      if (state !== "ready") {
        void this.deps.send(tabId, field.frame, { kind: "outline", doc, id: field.id, color: "red" });
        return;
      }
      if (field.value || this.tab(tabId).attachedIn === `${field.frame}:${doc}`) return;   // it holds a file
      const reply = await this.attach(tabId, job.job_id, field, doc,
        { original: false, restore: false, snapshot: true, force: false });
      const m = frames.get(field.frame);
      if (reply?.ok && reply.fields && m?.doc === doc) frames.set(field.frame, { ...m, fields: reply.fields });
    } catch (e) {
      console.debug("Job Copilot: attaching the résumé failed", e);
    }
  }

  /** One part of a file for a frame of the tab, only for the tab's own job. */
  async file(tabId: number, m: FileRequest): Promise<FileReply> {
    if (this.deps.job(tabId)?.job_id !== m.job_id) return { ok: false, error: "this tab is applying for another job" };
    try {
      const r = (await this.deps.ask("file", { job_id: m.job_id, which: m.which, part: m.part, format: m.format,
        original: m.original })) as FilePart;
      return { ok: true, ...r };
    } catch (e) {
      return { ok: false, error: message(e) };
    }
  }

  /** The panel's compare: the edits, from the helper. */
  async compare(tabId: number): Promise<void> {
    const job = this.deps.job(tabId);
    if (job) await this.loadEdits(job.job_id);
  }

  /** The panel's Revert: the helper rebuilds the résumé without that edit; its ready event re-attaches it. A
   *  refusal (it would change the page count) shows beside the edit. */
  async revert(tabId: number, blockId: string): Promise<void> {
    const jobId = this.deps.job(tabId)?.job_id;
    const cur = jobId === undefined ? undefined : this.jobs.get(jobId);
    if (jobId === undefined || !cur || cur.reverting) return;
    cur.reverting = blockId;
    delete cur.revertError;
    this.deps.changed();
    try {
      const r = (await this.deps.ask("resume_revert", { job_id: jobId, block_id: blockId })) as ResumeStatus;
      this.update(jobId, r, Array.isArray(r?.edits) ? r.edits : undefined);
    } catch (e) {
      const now = this.jobs.get(jobId);
      if (now) now.revertError = { block_id: blockId, message: message(e) };
    } finally {
      const now = this.jobs.get(jobId);
      if (now) delete now.reverting;
      this.deps.changed();
    }
  }

  /** The panel's Retry: tailoring starts again. */
  async retry(tabId: number): Promise<void> {
    const jobId = this.deps.job(tabId)?.job_id;
    if (jobId === undefined) return;
    try {
      const r = (await this.deps.ask("prepare", { job_id: jobId })) as ResumeStatus;
      this.update(jobId, r);
      if (r?.state === "ready") this.ready(jobId);
    } catch (e) {
      this.update(jobId, { state: "failed", error: message(e), code: toTabError(e).code });
    }
  }

  /** The panel's Use original résumé: the master résumé goes in the résumé field, even over the user's own file. */
  async useOriginal(tabId: number): Promise<void> {
    if (!await this.attachTab(tabId, { original: true, restore: true, snapshot: false, force: true })) {
      this.tab(tabId).attachError = "no résumé field on this page";
      this.deps.changed();
    }
  }

  private tab(tabId: number): TabPart {
    let t = this.tabs.get(tabId);
    if (!t) this.tabs.set(tabId, (t = {}));
    return t;
  }

  /** Records a status for the job, keeping the edits (unless new ones are given) and a revert in flight. */
  private update(jobId: number, s: ResumeStatus, edits?: ResumeEdit[]): void {
    if (typeof s?.state !== "string" || !STATES.has(s.state)) return;
    const old = this.jobs.get(jobId);
    this.jobs.set(jobId, defined<JobPart>({ state: s.state as JobPart["state"],
      changes: typeof s.changes === "number" ? s.changes : 0, error: s.error || undefined, code: s.code || undefined,
      reset_at: s.reset_at || undefined, edits: edits ?? old?.edits, reverting: old?.reverting, revertError: old?.revertError }));
    this.deps.changed();
  }

  /** The job's state: asked of the helper the first time (an event heard meanwhile wins). Undefined: unknown. */
  private async known(jobId: number): Promise<JobPart | undefined> {
    if (this.jobs.has(jobId)) return this.jobs.get(jobId);
    const heard = this.heard.get(jobId) ?? 0;
    try {
      const r = (await this.deps.ask("resume_diff", { job_id: jobId })) as ResumeStatus;
      if ((this.heard.get(jobId) ?? 0) === heard) this.update(jobId, r);
    } catch { /* unknown: the plan goes ahead */ }
    return this.jobs.get(jobId);
  }

  private async loadEdits(jobId: number): Promise<void> {
    const heard = this.heard.get(jobId) ?? 0;
    try {
      const r = (await this.deps.ask("resume_diff", { job_id: jobId })) as ResumeStatus;
      const edits = Array.isArray(r?.edits) ? r.edits : [];
      const cur = this.jobs.get(jobId);
      if ((this.heard.get(jobId) ?? 0) === heard || !cur) this.update(jobId, r, edits);
      else cur.edits = edits;
      this.deps.changed();
    } catch { /* the panel keeps what it shows */ }
  }

  /** Each tab applying for the job gets its résumé field filled again (the new file), restoring after it. */
  private ready(jobId: number): void {
    for (const [tabId, t] of this.tabs) {
      if (t.armed === jobId && this.deps.job(tabId)?.job_id === jobId) {
        void this.attachTab(tabId, { original: false, restore: true, snapshot: false, force: false });
      }
    }
  }

  /** Attaches to the tab's résumé field in the document its frame shows now. Null: the page has no résumé field. */
  private attachTab(tabId: number, o: AttachOptions): Promise<AttachReply | null> {
    const job = this.deps.job(tabId), frames = this.deps.frames(tabId);
    const field = frames && resumeFieldOf(unionFields(frames));
    const doc = field && frames?.get(field.frame)?.doc;
    if (!job || !field || doc === undefined) return Promise.resolve(null);
    return this.attach(tabId, job.job_id, field, doc, o);
  }

  private async attach(tabId: number, jobId: number, field: Field, doc: string, o: AttachOptions): Promise<AttachReply> {
    const tab = this.tab(tabId);
    tab.attaching = true;
    this.deps.changed();
    const cmd: AttachCommand = { kind: "attach", doc, id: field.id, job_id: jobId, ...o };
    const raw = await this.deps.send(tabId, field.frame, cmd).catch(() => null);
    const reply: AttachReply = raw && typeof raw === "object" && "ok" in raw ? raw as AttachReply
      : { ok: false, error: "the page changed", restored: [] };
    tab.attaching = false;
    if (reply.ok) {
      Object.assign(tab, { attached: reply.name, original: o.original, attachError: undefined, attachedIn: `${field.frame}:${doc}` });
      const back = reply.restored ?? [];
      if (back.length) {
        this.deps.amend(tabId, (v) => markRestored(v, field.frame, back, unionFields(this.deps.frames(tabId) ?? new Map())));
      }
    } else {
      Object.assign(tab, { attached: undefined, original: undefined, attachError: reply.error ?? "it did not stick" });
    }
    this.deps.changed();
    return reply;
  }
}
