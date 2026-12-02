import type { AppJob, AppView, CapturedField, RecordView, SubmitMessage } from "../shared/types";
import { toTabError } from "./session";

/*
 * What was sent, and whether it went through (spec §6.6-6.7). Each frame reports the user's submit with its field
 * values (SubmitMessage); the captures of one submit (same tab, within 2 s) become one `submitted` call, which
 * records them and banks the answers worth keeping. From the first capture the tab is watched for 30 s: its next
 * top-frame navigation, or a big change of a page's text or a dialog (reported by the frame), makes the background
 * read the page and ask the helper `confirm`. A page that confirms moves the job to applied. Anything else (the same
 * form with errors) changes nothing and the next submit is watched again. Mark applied does the same without Claude.
 * The job is the one the tab had at the submit: a later page of the tab may link to another. Everything outside
 * comes in through RecordDeps, so this runs in tests.
 */

export const COMBINE_MS = 2000;
export const WATCH_MS = 30000;
const POLL_MS = 500;
const POLLS = 30;   // the new page's content script answers once it has loaded and settled

export interface RecordDeps {
  ask(type: string, payload: object): Promise<unknown>;
  /** The tab's job now. */
  job(tabId: number): AppJob | undefined;
  /** Which résumé the tab's résumé field holds, when it holds one. */
  resume(tabId: number): "tailored" | "original" | undefined;
  /** The top frame's visible text once it has loaded and settled; null when it never answers. */
  pageText(tabId: number): Promise<string | null>;
  /** The tab's view changed. */
  changed(tabId: number): void;
  now?(): number;
}

interface TabRecord {
  tab: number;
  job: AppJob;
  pending: SubmitMessage[];
  /** The frame each pending capture came from. */
  frames: number[];
  timer?: ReturnType<typeof setTimeout>;
  /** The job's page-after-submit is being waited for until this time. */
  until: number;
  confirming: boolean;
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
      rec = { tab: tabId, job, pending: [], frames: [], until: 0, confirming: false, view: { applied: false } };
      this.tabs.set(tabId, rec);
    }
    return rec;
  }

  /** A frame of the tab reported the user's submit. */
  onSubmit(tabId: number, frameId: number, m: SubmitMessage): void {
    const job = this.deps.job(tabId) ?? this.tabs.get(tabId)?.job;
    if (!job) return;
    const rec = this.record(tabId, job);
    rec.until = this.now() + WATCH_MS;
    rec.pending.push(m);
    rec.frames.push(frameId);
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
      await this.deps.ask("submitted", { job_id: rec.job.job_id, ...combine(caps, frames), resume: this.deps.resume(rec.tab) });
    } catch { /* what was sent could not be recorded; the confirmation still counts */ }
  }

  /** A frame navigated: the top frame's next page may be the confirmation. */
  onCommitted(tabId: number, frameId: number): void {
    if (frameId === 0) void this.check(tabId, () => this.pollText(tabId));
  }

  /** A frame reported a big change of its page. */
  onChanged(tabId: number, text: string): void {
    void this.check(tabId, () => Promise.resolve(text));
  }

  private async pollText(tabId: number): Promise<string | null> {
    for (let i = 0; i < POLLS; i++) {
      const text = await this.deps.pageText(tabId).catch(() => null);
      if (text !== null) return text;
      await new Promise((r) => setTimeout(r, POLL_MS));
    }
    return null;
  }

  private async check(tabId: number, read: () => Promise<string | null>): Promise<void> {
    const rec = this.tabs.get(tabId);
    if (!rec || rec.confirming || rec.view.applied || this.now() > rec.until) return;
    rec.confirming = true;
    this.set(tabId, rec, { checking: true });
    try {
      const text = await read();
      await this.flush(rec);
      if (!text?.trim()) return;
      const r = (await this.deps.ask("confirm", { job_id: rec.job.job_id, text })) as { confirmed?: boolean; status?: string; note?: string };
      if (r?.confirmed) { rec.until = 0; this.done(tabId, rec, r); }
    } catch (e) {
      this.set(tabId, rec, { error: toTabError(e).message });
    } finally {
      rec.confirming = false;
      this.set(tabId, rec, { checking: undefined });
    }
  }

  /** The panel's Mark applied (also for a job whose submit was never seen). */
  async markApplied(tabId: number): Promise<void> {
    const job = this.deps.job(tabId) ?? this.tabs.get(tabId)?.job;
    if (!job) return;
    const rec = this.record(tabId, job);
    if (rec.view.marking || rec.view.applied) return;
    this.set(tabId, rec, { marking: true, error: undefined });
    try {
      await this.flush(rec);
      this.done(tabId, rec, (await this.deps.ask("mark_applied", { job_id: job.job_id })) as { status?: string; note?: string });
    } catch (e) {
      this.set(tabId, rec, { error: toTabError(e).message });
    } finally {
      this.set(tabId, rec, { marking: undefined });
    }
  }

  private done(tabId: number, rec: TabRecord, r: { status?: string; note?: string }): void {
    this.set(tabId, rec, r.status === "applied" ? { applied: true, note: undefined, error: undefined }
      : { note: r.note ?? `the job is ${r.status}`, error: undefined });
  }

  private set(tabId: number, rec: TabRecord, patch: Partial<RecordView>): void {
    rec.view = Object.fromEntries(Object.entries({ ...rec.view, ...patch }).filter(([, v]) => v !== undefined)) as unknown as RecordView;
    this.deps.changed(tabId);
  }

  /** The tab's view with its record, once it has submitted (a tab on a confirmation page has no form: its view is made). */
  decorate(tabId: number, view: AppView | null): AppView | null {
    const rec = this.tabs.get(tabId);
    if (!rec) return view;
    const base: AppView = view ?? { status: "idle", amber: [], red: [], questions: [], autoFill: true, job: rec.job };
    return { ...base, record: rec.view };
  }

  remove(tabId: number): void {
    clearTimeout(this.tabs.get(tabId)?.timer);
    this.tabs.delete(tabId);
  }
}
