import type {
  AppJob, AppView, AttachCommand, AttachReply, Field, FilePart, FileReply, FileRequest, FrameCommand, FrameForm,
  ParserChange, RestoredMessage, ResumeEdit, ResumeView,
} from "../shared/types";
import { markRestored, resumeFieldOf } from "./resume-fields";
import { toTabError, unionFields } from "./util";

export { markRestored, RESTORED, resumeFieldOf } from "./resume-fields";

/*
 * The tailored résumé in the background (spec §6.3 step 1). Per job: its state, asked once of the helper
 * (resume_diff) as soon as a tab links to the job and followed from then on through the helper's resume_status
 * events, and its edits once the panel asks to compare. Per tab: what its résumé field (resume-fields.ts) got.
 * On a form page:
 * - ready when a plan is about to be made: the résumé is attached first, the page settles (a site's parser fills
 *   fields from it), and the plan is made from the frame's fields as they are then (the parser's values included);
 * - not ready: the plan goes ahead at once and an empty résumé field is outlined red. When resume_status says ready,
 *   the frame showing the tab's résumé field (in the document it shows now) attaches it and puts back what the
 *   parser overwrote, then and later (a slow parser: `restored`). Every later ready (a revert, a retry) attaches the
 *   new file again.
 * A field already holding a file is never given one by itself, unless it is the one attached here for the job the
 * tab was linked to before; the frame refuses a field with the user's own file unless the user asked (Use original
 * résumé). What the field got belongs to the job it was attached for: after a relink or Change the panel says the
 * field holds the résumé tailored for another job (and it is outlined red) until this job's goes in, and `used` names
 * no résumé for this job meanwhile. Everything outside comes in through ResumeDeps, so this runs in tests.
 */

const STATES = new Set<string>(["none", "running", "ready", "failed", "interrupted"]);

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
  frames(tabId: number): Map<number, FrameForm> | undefined;
  /** Changes the tab's application view (Orchestrator.amend). */
  amend(tabId: number, fn: (view: AppView) => AppView): void;
  /** Some tab's view changed. */
  changed(): void;
  /** The résumé is ready for this tab: the orchestrator's policy decides whether it goes in by itself (attachNow). */
  ready?(tabId: number): void;
  /** After a site's résumé parser: put back what it overwrote (always), leave it (never), or let the user decide (ask).
   *  Absent: always. */
  restoreMode?(tabId: number): "ask" | "always" | "never";
  /** Keep the site's: these fields are the site's now (bulk and automatic fills leave them). */
  keepSites?(tabId: number, ids: string[]): void;
}

type JobPart = Pick<ResumeView, "state" | "changes" | "error" | "code" | "reset_at" | "edits" | "reverting" | "revertError">;
interface TabPart {
  /** The job whose résumé this tab's form gets: set once a plan is about to be made. */
  armed?: number;
  /** The job and "<frame>:<doc>" a file was last attached for (one the site then removed included). */
  attachedIn?: { job: number; at: string };
  /** The job the last attach (and the fields below) was for. */
  for?: number;
  attaching?: boolean;
  attached?: string;
  original?: boolean;
  attachError?: string;
  removed?: boolean;
  /** What the site's parser changed in "<frame>:<doc>" after the last attach (restore "ask"), until the user decides. */
  parser?: { frame: number; doc: string; changes: Map<string, ParserChange> };
}
type AttachOptions = Pick<AttachCommand, "original" | "restore" | "snapshot" | "force" | "which">;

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
  private asking = new Map<number, Promise<JobPart | undefined>>();   // per job, its first resume_diff in flight

  constructor(private readonly deps: ResumeDeps) {}

  /** The tab's view with its job's résumé, once that is known: what its résumé field got for this job, or that the
   *  field still holds the file attached for another job. */
  decorate(tabId: number, view: AppView | null): AppView | null {
    const job = view?.job ? this.jobs.get(view.job.job_id) : undefined;
    if (!view?.job || !job) return view;
    const tab = this.tabs.get(tabId) ?? {};
    const frames = this.deps.frames(tabId);
    const autofill = [...(frames?.values() ?? [])].some((m) => m.autofill);
    const mine: TabPart = tab.for === view.job.job_id ? tab : {};
    const field = frames && resumeFieldOf(unionFields(frames));
    const other = !!field && tab.attachedIn !== undefined && tab.attachedIn.job !== view.job.job_id
      && tab.attachedIn.at === `${field.frame}:${frames.get(field.frame)?.doc}` && !tab.attaching;
    return { ...view, resume: defined<ResumeView>({ ...job, attaching: mine.attaching || undefined, attached: mine.attached,
      original: mine.original || undefined, attachError: mine.attachError, removed: mine.removed || undefined,
      otherJob: other || undefined, autofillStep: autofill || undefined, parserChanged: this.parserChanged(tabId) }) };
  }

  /** The fields the parser changed that the frame still shows in the same document: for the panel's banner. */
  private parserChanged(tabId: number): { id: string; label: string }[] | undefined {
    const p = this.tabs.get(tabId)?.parser;
    const form = p && this.deps.frames(tabId)?.get(p.frame);
    if (!p || !form || form.doc !== p.doc) return undefined;
    const out = [...p.changes.keys()].map((id) => form.fields.find((f) => f.id === id)).filter((f): f is Field => !!f)
      .map((f) => ({ id: f.id, label: f.label }));
    return out.length ? out : undefined;
  }

  /** What the parser changed, kept (with what was kept before for the same document) until Restore mine / Keep the site's. */
  private noteChanges(tabId: number, frame: number, doc: string, changes: ParserChange[] | undefined): void {
    if (!Array.isArray(changes) || !changes.length) return;
    const tab = this.tab(tabId);
    if (!tab.parser || tab.parser.frame !== frame || tab.parser.doc !== doc) tab.parser = { frame, doc, changes: new Map() };
    for (const c of changes) if (c && typeof c.id === "string") tab.parser.changes.set(c.id, c);
  }

  /** The panel's Restore mine: the extension's values go back where the parser changed them (never where the user
   *  has edited since: the frame checks). */
  async restoreMine(tabId: number): Promise<void> {
    const p = this.tabs.get(tabId)?.parser;
    if (!p) return;
    this.tab(tabId).parser = undefined;
    this.deps.changed();
    const back = await this.deps.send(tabId, p.frame, { kind: "restore", doc: p.doc, ids: [...p.changes.keys()] }).catch(() => null);
    if (!Array.isArray(back) || !back.length) return;
    const frames = this.deps.frames(tabId);
    if (frames?.get(p.frame)?.doc !== p.doc) return;
    this.deps.amend(tabId, (v) => markRestored(v, p.frame, back as AttachReply["restored"], unionFields(frames)));
    this.deps.changed();
  }

  /** The panel's Keep the site's: the parser's values stay, and those fields are the site's from now on. */
  keepSites(tabId: number): void {
    const p = this.tabs.get(tabId)?.parser;
    if (!p) return;
    this.tab(tabId).parser = undefined;
    this.deps.keepSites?.(tabId, [...p.changes.keys()]);
    this.deps.changed();
  }

  /** What the attach command's restore is, from the restoreAfterParser setting. */
  private restore(tabId: number): AttachCommand["restore"] {
    const mode = this.deps.restoreMode?.(tabId) ?? "always";
    return mode === "ask" ? "ask" : mode === "always";
  }

  remove(tabId: number): void {
    this.tabs.delete(tabId);
  }

  /** Which résumé the tab's résumé field holds for job `jobId`: undefined when nothing was attached here for it (the
   *  field may hold another job's). */
  used(tabId: number, jobId: number): "tailored" | "original" | undefined {
    const tab = this.tabs.get(tabId);
    return tab?.attached && tab.attachedIn?.job === jobId ? (tab.original ? "original" : "tailored") : undefined;
  }

  /** The tab was linked to a job: its résumé's state is learnt now, résumé field or not. */
  linked(_tabId: number, job: AppJob): void {
    void this.known(job.job_id);
  }

  /** Fields a frame put back after the attach command had replied (a slow parser), for the document it still shows. */
  restored(tabId: number, frameId: number, m: RestoredMessage): void {
    const frames = this.deps.frames(tabId);
    if (frames?.get(frameId)?.doc !== m.doc) return;
    if (Array.isArray(m.changed) && m.changed.length) {   // a slower parser, with restore "ask": asked about too
      this.noteChanges(tabId, frameId, m.doc, m.changed);
      this.deps.changed();
    }
    if (!Array.isArray(m.restored) || !m.restored.length) return;
    this.deps.amend(tabId, (v) => markRestored(v, frameId, m.restored, unionFields(frames)));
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

  /** Before the tab's plan: attaches the résumé when it is ready and the résumé field has no file yet (or only the
   *  one attached here for another job), and gives the plan that frame's fields as they are afterwards; an empty
   *  field waiting for it is outlined red. Never throws. */
  async beforePlan(tabId: number, job: AppJob, frames: Map<number, FrameForm>, attach = true): Promise<void> {
    try {
      const tab = this.tab(tabId);
      tab.armed = job.job_id;
      const field = resumeFieldOf(unionFields(frames));
      if (!field) return;
      const state = (await this.known(job.job_id))?.state;
      const doc = frames.get(field.frame)?.doc;
      if (doc === undefined) return;
      const here = tab.attachedIn?.at === `${field.frame}:${doc}`;   // a file went in here (perhaps for another job)
      if (here && tab.attachedIn?.job === job.job_id) return;
      if (field.value && !here) return;                               // the user's own file
      if (state === "ready" && !attach) return;   // the user attaches it (attachResume is manual)
      if (state !== "ready") {   // empty, or holding another job's résumé: red until this job's goes in
        if (!field.value || here) void this.deps.send(tabId, field.frame, { kind: "outline", doc, id: field.id, color: "red" });
        return;
      }
      const reply = await this.attach(tabId, job.job_id, field, doc,
        { original: false, restore: false, snapshot: true, force: false });
      const m = frames.get(field.frame);
      if ((reply.ok || reply.removed) && reply.fields && m?.doc === doc) frames.set(field.frame, { ...m, fields: reply.fields });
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
    if (!await this.attachTab(tabId, { original: true, restore: this.restore(tabId), snapshot: false, force: true })) {
      Object.assign(this.tab(tabId), { for: this.deps.job(tabId)?.job_id, attachError: "no résumé field found on this page",
        removed: undefined });
      this.deps.changed();
    }
  }

  /** The job's cover letter PDF into the tab's cover letter field `field` (document `doc`): the same attach as the
   *  résumé's, without a parser to restore after, and without touching the résumé's state in the panel. The frame
   *  refuses a field holding the user's own file unless `force`. */
  attachCover(tabId: number, jobId: number, field: Field, doc: string, force = false): Promise<AttachReply> {
    return this.attach(tabId, jobId, field, doc, { original: false, restore: false, snapshot: false, force, which: "cover" });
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

  /** The job's state: asked of the helper the first time, once however many ask (an event heard meanwhile wins).
   *  Undefined: unknown. */
  private known(jobId: number): Promise<JobPart | undefined> {
    if (this.jobs.has(jobId)) return Promise.resolve(this.jobs.get(jobId));
    let p = this.asking.get(jobId);
    if (!p) {
      const heard = this.heard.get(jobId) ?? 0;
      p = (async () => {
        try {
          const r = (await this.deps.ask("resume_diff", { job_id: jobId })) as ResumeStatus;
          if ((this.heard.get(jobId) ?? 0) === heard) this.update(jobId, r);
        } catch { /* unknown: the plan goes ahead */ }
        this.asking.delete(jobId);
        return this.jobs.get(jobId);
      })();
      this.asking.set(jobId, p);
    }
    return p;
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
  /** The résumé of a job became ready: each tab applying for it with a résumé field asks the policy (deps.ready),
   *  or without one attaches it at once. */
  private ready(jobId: number): void {
    for (const [tabId, t] of this.tabs) {
      if (t.armed === jobId && this.deps.job(tabId)?.job_id === jobId) {
        if (this.deps.ready) this.deps.ready(tabId);
        else void this.attachNow(tabId);
      }
    }
  }

  /** The dock's Attach: the tailored résumé (or the master, `original`) into the tab's résumé field. It replaces a file
   *  there only when that file is one the extension attached in this document; the user's own is kept. Null: the
   *  page has no résumé field. */
  attachDoc(tabId: number, original: boolean): Promise<AttachReply | null> {
    const frames = this.deps.frames(tabId);
    const field = frames && resumeFieldOf(unionFields(frames));
    const doc = field && frames?.get(field.frame)?.doc;
    const mine = !!field && doc !== undefined && this.tabs.get(tabId)?.attachedIn?.at === `${field.frame}:${doc}`;
    return this.attachTab(tabId, { original, restore: this.restore(tabId), snapshot: false, force: mine });
  }

  /** Attaches the job's tailored résumé to the tab's résumé field now, putting back what a parser overwrote. */
  async attachNow(tabId: number): Promise<void> {
    await this.attachTab(tabId, { original: false, restore: this.restore(tabId), snapshot: false, force: false });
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
    const cover = o.which === "cover";
    if (!cover) {
      if (tab.for !== jobId) Object.assign(tab, { for: jobId, attached: undefined, original: undefined, attachError: undefined,
        removed: undefined });
      tab.attaching = true;
      this.deps.changed();
    }
    const cmd: AttachCommand = { kind: "attach", doc, id: field.id, job_id: jobId, ...o };
    const raw = await this.deps.send(tabId, field.frame, cmd).catch(() => null);
    const reply: AttachReply = raw && typeof raw === "object" && "ok" in raw ? raw as AttachReply
      : { ok: false, error: "the page changed", restored: [] };
    if (cover) return reply;   // no parser to restore after, and the résumé's state stays as it is
    tab.attaching = false;
    if (reply.ok || reply.removed) {   // a file the site took out again is not attached again by itself either
      tab.attachedIn = { job: jobId, at: `${field.frame}:${doc}` };
      Object.assign(tab, reply.ok ? { attached: reply.name, original: o.original, attachError: undefined, removed: undefined }
        : { attached: undefined, original: undefined, attachError: undefined, removed: true });
      tab.parser = undefined;   // a new attach: what an earlier parser changed is no longer the question
      this.noteChanges(tabId, field.frame, doc, reply.changed);
      const back = reply.restored ?? [];
      if (back.length) {
        this.deps.amend(tabId, (v) => markRestored(v, field.frame, back, unionFields(this.deps.frames(tabId) ?? new Map())));
      }
    } else {
      Object.assign(tab, { attached: undefined, original: undefined, removed: undefined,
        attachError: reply.error ?? "it did not stick" });
    }
    this.deps.changed();
    return reply;
  }
}
