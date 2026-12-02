import type { AppJob, AppView, CapturedField, RecordView, SubmitMessage } from "../shared/types";
import { APPLIED_STATUSES } from "../shared/status";
import { toTabError } from "./session";

/*
 * What was sent, and whether it went through (spec §6.6-6.7). Each frame reports the user's submit with its field
 * values (SubmitMessage); one is taken only from a document of the tab's own application form, for the job the tab
 * is linked to now, and never for a job that is applied already. The captures of one submit (same tab, within 2 s)
 * become one `submitted` call, which records them and banks the answers worth keeping. From the first capture the
 * tab is watched for 30 s: the next navigation of its top frame or of a frame that sent a capture (never one the user
 * typed, bookmarked or went back to), or a big change of a frame's page text or a dialog (reported by the frame),
 * makes the background read that page and ask the helper `confirm`, which moves the job to applied if the page clearly
 * says so. Anything else (the same form with errors, a "Submitting..." page) changes nothing; the watch goes on until
 * its 30 s are over, and an event that comes while a page is being checked is checked next. Mark applied does the same
 * without Claude, for the job the panel names.
 * The record belongs to the job: it shows only on that job's view, or for 10 minutes after a confirmation on a tab
 * that has no form any more. Everything outside comes in through RecordDeps, so this runs in tests.
 */

export const COMBINE_MS = 2000;
export const WATCH_MS = 30000;
export const TELL_MS = 10 * 60 * 1000;
const POLL_MS = 500;
const POLLS = 30;   // the new page's content script answers once it has loaded and settled
/** Navigations the user made by hand, or went back to: not the outcome of a submit. */
const NOT_OUTCOMES = new Set(["typed", "auto_bookmark", "generated"]);

export interface RecordDeps {
  ask(type: string, payload: object): Promise<unknown>;
  /** The tab's job now. */
  job(tabId: number): AppJob | undefined;
  /** The documents of the tab's application form, in every frame. */
  docs(tabId: number): string[];
  /** Which résumé the tab's résumé field holds, when it holds one. */
  resume(tabId: number): "tailored" | "original" | undefined;
  /** What the job's cover letter went into on the form: its PDF, its text, or nothing. */
  cover(tabId: number, jobId: number): "pdf" | "text" | null;
  /** The frame's visible text once it has loaded and settled; null when it never answers. */
  pageText(tabId: number, frameId: number): Promise<string | null>;
  /** The tab's view changed. */
  changed(tabId: number): void;
  /** The job is applied now (what is cached about its start is stale). */
  applied?(job: AppJob): void;
  now?(): number;
}

type Read = () => Promise<string | null>;
interface TabRecord {
  tab: number;
  job: AppJob;
  pending: SubmitMessage[];
  /** The frame each pending capture came from. */
  frames: number[];
  /** Every frame that sent a capture. */
  sent: Set<number>;
  timer?: ReturnType<typeof setTimeout>;
  /** A page after the submit is waited for until this time. */
  until: number;
  confirming: boolean;
  /** The latest page that came while another was being checked. */
  queued?: Read;
  appliedAt?: number;
  /** The last capture or outcome: the record shows on a tab with no form for a while after it. */
  active?: number;
  view: RecordView;
}

/** One `submitted` payload from the captures of one submit: values and fields of every frame (IDs carry the frame). */
export function combine(caps: SubmitMessage[], frames: number[]): { url: string; values: Record<string, unknown>; fields: Record<string, CapturedField> } {
  const top = frames.indexOf(0);
  return {
    url: caps[top >= 0 ? top : 0].url,
    values: Object.assign({}, ...caps.map((c) => c.values)),
    fields: Object.assign({}, ...caps.map((c) => c.fields)),
  };
}

export class Records {
  private tabs = new Map<number, TabRecord>();

  constructor(private readonly deps: RecordDeps) {}

  private now = (): number => (this.deps.now ?? Date.now)();

  private record(tabId: number, job: AppJob): TabRecord {
    let rec = this.tabs.get(tabId);
    if (!rec || rec.job.job_id !== job.job_id) {
      rec = { tab: tabId, job: { ...job }, pending: [], frames: [], sent: new Set(), until: 0, confirming: false, view: { applied: false } };
      this.tabs.set(tabId, rec);
    }
    return rec;
  }

  /** A frame of the tab reported the user's submit. */
  onSubmit(tabId: number, frameId: number, m: SubmitMessage): void {
    const job = this.deps.job(tabId);
    if (!job || !this.deps.docs(tabId).includes(m.doc) || !Object.keys(m.fields ?? {}).length) return;
    const before = this.tabs.get(tabId);
    const status = before?.job.job_id === job.job_id ? before.job.status : job.status;
    if (before?.job.job_id === job.job_id && before.view.applied) return;
    if (APPLIED_STATUSES.includes(status ?? "")) return;
    const rec = this.record(tabId, job);
    rec.until = this.now() + WATCH_MS;
    rec.active = this.now();
    rec.pending.push(m);
    rec.frames.push(frameId);
    rec.sent.add(frameId);
    rec.timer ??= setTimeout(() => void this.flush(rec), COMBINE_MS);
    this.deps.changed(tabId);
  }

  /** The captures so far go to the helper (waited for, so a confirm after them finds what was sent). */
  private async flush(rec: TabRecord): Promise<void> {
    clearTimeout(rec.timer);
    rec.timer = undefined;
    if (!rec.pending.length) return;
    const caps = rec.pending, frames = rec.frames;
    rec.pending = [];
    rec.frames = [];
    try {
      await this.deps.ask("submitted", { job_id: rec.job.job_id, ...combine(caps, frames), resume: this.deps.resume(rec.tab),
        cover: this.deps.cover(rec.tab, rec.job.job_id) });
    } catch { /* what was sent could not be recorded; the confirmation still counts */ }
  }

  /** A frame navigated: the next page of the top frame, or of a frame that sent a capture, may be the confirmation
   *  (unless the user went there by hand or came back to it). */
  onCommitted(tabId: number, frameId: number, transitionType?: string, qualifiers: string[] = []): void {
    const rec = this.tabs.get(tabId);
    if (!rec || !(frameId === 0 || rec.sent.has(frameId))) return;
    if (NOT_OUTCOMES.has(transitionType ?? "") || qualifiers.includes("forward_back") || qualifiers.includes("from_address_bar")) return;
    void this.check(tabId, () => this.pollText(tabId, frameId));
  }

  /** A frame reported a big change of its page. */
  onChanged(tabId: number, text: string): void {
    void this.check(tabId, () => Promise.resolve(text));
  }

  private async pollText(tabId: number, frameId: number): Promise<string | null> {
    for (let i = 0; i < POLLS; i++) {
      const text = await this.deps.pageText(tabId, frameId).catch(() => null);
      if (text !== null) return text;
      await new Promise((r) => setTimeout(r, POLL_MS));
    }
    return null;
  }

  private async check(tabId: number, read: Read): Promise<void> {
    const rec = this.tabs.get(tabId);
    if (!rec || rec.view.applied || this.now() > rec.until) return;
    if (rec.confirming) { rec.queued = read; return; }   // checked once the page being checked is
    rec.confirming = true;
    this.set(tabId, rec, { checking: true });
    try {
      for (let next: Read | undefined = read; next && this.now() <= rec.until; next = rec.queued) {
        rec.queued = undefined;
        const text = await next();
        await this.flush(rec);
        if (!text?.trim()) continue;
        const r = (await this.deps.ask("confirm", { job_id: rec.job.job_id, text })) as { confirmed?: boolean; status?: string; note?: string };
        rec.active = this.now();
        if (r?.confirmed) { this.done(tabId, rec, r); break; }
      }
    } catch (e) {
      this.set(tabId, rec, { error: toTabError(e).message });
    } finally {
      rec.confirming = false;
      rec.queued = undefined;
      this.set(tabId, rec, { checking: undefined });
    }
  }

  /** The panel's Mark applied, for the job it shows: the tab's job, or the one this tab recorded. */
  async markApplied(tabId: number, jobId: number): Promise<void> {
    const now = this.deps.job(tabId), mine = this.tabs.get(tabId)?.job;
    const job = now?.job_id === jobId ? now : mine?.job_id === jobId ? mine : undefined;
    if (!job) return;
    const rec = this.record(tabId, job);
    if (rec.view.marking || rec.view.applied) return;
    this.set(tabId, rec, { marking: true, error: undefined });
    try {
      await this.flush(rec);
      this.done(tabId, rec, (await this.deps.ask("mark_applied", { job_id: jobId })) as { status?: string; note?: string });
    } catch (e) {
      this.set(tabId, rec, { error: toTabError(e).message });
    } finally {
      this.set(tabId, rec, { marking: undefined });
    }
  }

  /** The helper says the job's status is now `status` (Mark applied in My jobs): each tab's record of it shows that. */
  jobStatus(jobId: number, status: string): void {
    for (const [tabId, rec] of this.tabs) if (rec.job.job_id === jobId) this.done(tabId, rec, { status });
  }

  private done(tabId: number, rec: TabRecord, r: { status?: string; note?: string }): void {
    rec.active = this.now();
    if (r.status) rec.job.status = r.status;
    if (r.status === "applied") {
      rec.until = 0;
      rec.appliedAt = this.now();
      this.deps.applied?.(rec.job);
      this.set(tabId, rec, { applied: true, note: undefined, error: undefined });
    } else {
      this.set(tabId, rec, { note: r.note ?? `the job is ${r.status}`, error: undefined });
    }
  }

  private set(tabId: number, rec: TabRecord, patch: Partial<RecordView>): void {
    rec.view = Object.fromEntries(Object.entries({ ...rec.view, ...patch }).filter(([, v]) => v !== undefined)) as unknown as RecordView;
    this.deps.changed(tabId);
  }

  /** The view with its job's record and status, when the view is that job's. A tab with no view (no form, and no job:
   *  a confirmation page, a "we'll be in touch" one, or one that matched a posting and is linking again) is given a view
   *  of the job for 10 minutes after a confirmation, or after the last submit or check unless the tab is linked to
   *  another job now: it shows "Checking..." and Mark applied. */
  decorate(tabId: number, view: AppView | null): AppView | null {
    const rec = this.tabs.get(tabId);
    if (!rec) return view;
    if (view) {
      if (view.job?.job_id !== rec.job.job_id) return view;
      return { ...view, job: { ...view.job, ...(rec.job.status ? { status: rec.job.status } : {}) }, record: rec.view };
    }
    const recent = (t?: number): boolean => t !== undefined && this.now() - t < TELL_MS;
    const now = this.deps.job(tabId);
    if (!(rec.view.applied && recent(rec.appliedAt)) && !((!now || now.job_id === rec.job.job_id) && recent(rec.active))) return null;
    return { status: "idle", amber: [], red: [], questions: [], autoFill: true, job: rec.job, record: rec.view };
  }

  remove(tabId: number): void {
    const rec = this.tabs.get(tabId);
    if (rec) void this.flush(rec);   // what the user sent is recorded even if the tab closes at once
    this.tabs.delete(tabId);
  }
}
