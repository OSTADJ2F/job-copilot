import type { AppJob, AppView, AttachReply, CoverView, Field, FormMessage, ItemResult, PlanItem } from "../shared/types";
import { coverFieldsOf } from "./cover-fields";
import { toTabError, unionFields } from "./session";

export { coverFieldOf, coverFieldsOf, isCoverField } from "./cover-fields";

/*
 * The cover letter in the background (spec §6.5). Per tab (and job): the letter the helper wrote (`cover_letter`),
 * and what the tab's cover letter field got. The cover flow owns that field: the fill plan's own item for it is
 * dropped (session.ts), and
 * - when a plan is about to be made for a form with a cover letter field that holds nothing, the letter is asked for
 *   (once per field of a document) in the background, without holding the plan up, and goes only into the fields that
 *   held nothing then and still hold nothing (or the letter written before): a textarea gets it as a plan item
 *   (`drafted`: it goes through the frame's applyItems, so the user's edits are respected and the field is outlined
 *   amber), a file field gets the PDF through the résumé's attach path (with `which: "cover"`; a file the user chose
 *   is kept);
 * - the panel's Write cover letter does the same on request (and shows the letter even when the form has no such
 *   field), Regenerate asks for a new one, and Save sends the user's edit, which goes into the field again.
 * Nothing is ever clicked or submitted, and no file dialog opens. Everything outside comes in through CoverDeps.
 */

export interface CoverDeps {
  ask(type: string, payload: object): Promise<unknown>;
  /** Fills items planned for document `doc` in one frame of the tab (applyItems): its results, or null when the frame is gone. */
  fill(tabId: number, frameId: number, doc: string, items: PlanItem[]): Promise<ItemResult[] | null>;
  /** Attaches the job's cover letter PDF to a file field (Resumes.attachCover). */
  attach(tabId: number, jobId: number, field: Field, doc: string): Promise<AttachReply>;
  job(tabId: number): AppJob | undefined;
  frames(tabId: number): Map<number, FormMessage> | undefined;
  /** Some tab's view changed. */
  changed(): void;
}

/** What is asked of the helper: the saved letter (nothing), a new one, or the user's own text. `empty`: an automatic
 *  request, for these fields only ("<frame>:<doc>:<id>"), the ones that held nothing when it was made. */
interface Request { regenerate?: boolean; text?: string; empty?: Set<string> }

const fieldKey = (f: Field, doc: string): string => `${f.frame}:${doc}:${f.id}`;

interface TabPart {
  job: number;
  state: CoverView["state"];
  text?: string;
  words?: number;
  error?: string;
  code?: string;
  reset_at?: string;
  delivered?: string;
  /** What the form got: the PDF (attached), or the letter's text. */
  deliveredAs?: "pdf" | "text";
  deliverError?: string;
  /** A request is in flight (its delivery to the form included). */
  busy?: boolean;
  /** The Save or Regenerate that came in meanwhile: runs next. */
  pending?: Request;
  /** The job, frame, document and field the plan cycle last asked for. */
  requested?: string;
}

/** An error's message without its "code: " prefix (RequestTracker adds it). */
function message(e: unknown): string {
  const t = toTabError(e);
  return t.message.startsWith(`${t.code}: `) ? t.message.slice(t.code.length + 2) : t.message;
}

const defined = <T extends object>(o: T): T =>
  Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined)) as T;

export class Covers {
  private tabs = new Map<number, TabPart>();

  constructor(private readonly deps: CoverDeps) {}

  /** The tab's view with its job's cover letter, whenever the tab is linked to a job. */
  decorate(tabId: number, view: AppView | null): AppView | null {
    if (!view?.job) return view;
    const part = this.tabs.get(tabId);
    const mine = part?.job === view.job.job_id ? part : undefined;
    const fields = coverFieldsOf(unionFields(this.deps.frames(tabId) ?? new Map()));
    const cover = defined<CoverView>({ state: mine?.state ?? "none", mode: fields.some((f) => f.kind === "file") ? "file" : "text",
      field: fields.length > 0, busy: mine?.busy || undefined, text: mine?.text, words: mine?.words, error: mine?.error,
      code: mine?.code, reset_at: mine?.reset_at, delivered: mine?.delivered, deliverError: mine?.deliverError });
    return { ...view, cover };
  }

  remove(tabId: number): void {
    this.tabs.delete(tabId);
  }

  /** Before the tab's plan: a cover letter field holding nothing, not asked for yet in this document, starts the
   *  letter in the background. Never throws, never waits. */
  onPlan(tabId: number, job: AppJob, frames: Map<number, FormMessage>): void {
    try {
      // a field with something in it is the user's: only empty ones start a letter
      const fields = coverFieldsOf(unionFields(frames)).filter((f) => !f.value && frames.get(f.frame)?.doc !== undefined);
      if (!fields.length) return;
      const part = this.part(tabId, job.job_id);
      const empty = fields.map((f) => fieldKey(f, frames.get(f.frame)!.doc));
      const key = `${job.job_id}:${empty.join(",")}`;
      if (part.busy || part.requested === key) return;
      part.requested = key;
      void this.run(tabId, { empty: new Set(empty) });
    } catch (e) {
      console.debug("Job Copilot: starting the cover letter failed", e);
    }
  }

  /** The panel's Write cover letter: the saved letter, or a new one, into the field (when the form has one). */
  write(tabId: number): Promise<void> {
    return this.run(tabId, {});
  }

  /** The panel's Regenerate: a new letter, into the field again. */
  regenerate(tabId: number): Promise<void> {
    return this.run(tabId, { regenerate: true });
  }

  /** The panel's Save: the user's own text becomes the letter and goes into the field again. */
  save(tabId: number, text: string): Promise<void> {
    return this.run(tabId, { text });
  }

  private part(tabId: number, jobId: number): TabPart {
    let part = this.tabs.get(tabId);
    if (!part || part.job !== jobId) this.tabs.set(tabId, (part = { job: jobId, state: "none" }));
    return part;
  }

  /** Runs a request, then the one that came in meanwhile. A Save or Regenerate during a run waits its turn (the latest
   *  one only; a Save is never dropped); a plain Write meanwhile is not needed, the letter is on its way. */
  private async run(tabId: number, o: Request): Promise<void> {
    const jobId = this.deps.job(tabId)?.job_id;
    if (jobId === undefined) return;
    const part = this.part(tabId, jobId);
    if (part.busy) {
      if (o.text !== undefined || o.regenerate) part.pending = o;
      return;
    }
    part.busy = true;
    try {
      for (let next: Request | undefined = o; next; next = part.pending) {
        part.pending = undefined;
        await this.once(tabId, jobId, part, next);
      }
    } finally {
      part.busy = false;
      this.deps.changed();
    }
  }

  private async once(tabId: number, jobId: number, part: TabPart, o: Request): Promise<void> {
    const mode = this.modeOf(tabId), before = part.text;
    Object.assign(part, { state: "writing", error: undefined, code: undefined, reset_at: undefined,
      delivered: undefined, deliveredAs: undefined, deliverError: undefined });
    this.deps.changed();
    try {
      const r = (await this.deps.ask("cover_letter", { job_id: jobId, mode, ...(o.regenerate ? { regenerate: true } : {}),
        ...(o.text !== undefined ? { text: o.text } : {}) })) as { text?: string; words?: number };
      if (typeof r?.text !== "string") throw new Error("internal: the helper sent no letter");
      Object.assign(part, { state: "ready", text: r.text, words: typeof r.words === "number" ? r.words : undefined });
      this.deps.changed();
      // automatic: only a field that held nothing at the request and holds nothing, or a letter of ours, now
      const mayFill = (f: Field, doc: string): boolean => !o.empty
        || (o.empty.has(fieldKey(f, doc)) && (!f.value || f.value === before || f.value === part.text));
      await this.deliver(tabId, jobId, part, mode, mayFill);
    } catch (e) {
      const t = toTabError(e);
      Object.assign(part, { state: "failed", error: message(e), code: t.code, reset_at: t.reset_at });
    }
  }

  /** What the tab's form got of the job's cover letter: the PDF, the text, or nothing (then none is recorded as sent). */
  delivery(tabId: number, jobId: number): "pdf" | "text" | null {
    const part = this.tabs.get(tabId);
    return part?.job === jobId ? part.deliveredAs ?? null : null;
  }

  /** How the letter is asked for: as a PDF (which also returns the text) when the form has a cover letter file field,
   *  else as text. */
  private modeOf(tabId: number): "text" | "file" {
    return coverFieldsOf(unionFields(this.deps.frames(tabId) ?? new Map())).some((f) => f.kind === "file") ? "file" : "text";
  }

  /** Puts the letter in each of the form's cover letter fields as they are now (those `mayFill` allows): a text field
   *  gets the text, a file field the PDF (both, when the form has both). The form may have changed since the request:
   *  a file field that appeared after a text request is left for the next Write. */
  private async deliver(tabId: number, jobId: number, part: TabPart, mode: "text" | "file",
    mayFill: (f: Field, doc: string) => boolean): Promise<void> {
    const frames = this.deps.frames(tabId);
    if (!frames || this.deps.job(tabId)?.job_id !== jobId || part.text === undefined) return;
    const done: string[] = [], failed: string[] = [];
    for (const field of coverFieldsOf(unionFields(frames))) {
      const doc = frames.get(field.frame)?.doc;
      if (doc === undefined || !mayFill(field, doc)) continue;
      if (field.kind === "file" && mode !== "file") {
        failed.push("The form changed; press Write cover letter again");
      } else if (field.kind === "file") {
        const r = await this.deps.attach(tabId, jobId, field, doc);
        if (r.ok) { done.push(`Attached ${r.name ?? "the cover letter"}`); part.deliveredAs = "pdf"; }
        else failed.push(r.removed ? "This site removed the file; attach it yourself" : `Couldn't attach it: ${r.error ?? "it did not stick"}`);
      } else {
        const item: PlanItem = { id: field.id, action: "fill", value: part.text, source: "drafted", reason: "cover letter" };
        const r = (await this.deps.fill(tabId, field.frame, doc, [item]).catch(() => null))?.[0];
        if (r?.state === "filled" || r?.state === "same") { done.push("Filled into the form"); part.deliveredAs ??= "text"; }
        else if (r?.state === "user") failed.push("You've already changed that field, so it was left alone");
        else failed.push(`Couldn't fill it${r?.error ? `: ${r.error}` : r ? "" : ": the page changed"}`);
      }
    }
    part.delivered = done.join("; ") || undefined;
    part.deliverError = failed.join("; ") || undefined;
  }
}
