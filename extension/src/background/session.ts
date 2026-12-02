import { APPLIED_STATUSES } from "../shared/status";
import { isCoverField } from "./cover-fields";
import type { HelperError } from "./requests";
import { siteOf } from "./site-identity";
import type {
  AnswerOutcome, AnswerRequest, AppJob, AppView, DigestResult, Field, FixAction, FixRequest, FormMessage, ItemResult, PlanItem, PostingRef, Source, TabError,
} from "../shared/types";

/*
 * Application sessions, one per tab. Each frame holding a form reports its fields (onForm). The tab is linked
 * once to a job: a posting this tab digested itself, else the one its opener showed when it opened, else a saved
 * job the helper finds (`link`), else a digest of the application page itself; then `start_application`. With
 * auto-fill on, one `fill_plan` covers every frame's fields; each frame gets its own items back and reports
 * what it did, which becomes the panel's view. Plans run one at a time per tab; forms that arrive meanwhile
 * are planned together afterwards. The same questions again in the same documents (new field IDs, but the
 * same kinds, labels, sections and options: the page re-rendered them) are not planned again, so a page that
 * re-renders after every fill can't loop; a new document (a reload) is. Field IDs restart in every document,
 * so each frame's plan goes back only while that frame still shows the document it was made for (`doc`); a
 * plan that came back for a document no longer shown marks nothing as planned. A
 * not_application_form refusal (a password field in some frame) stops filling silently until no frame shows
 * a password. Everything outside (helper, frames, tabs, panel) comes in through AppDeps, so this runs in tests.
 */

type LinkEnd = "linked" | "failed" | "dropped";

export interface AppDeps {
  /** A helper request. */
  ask(type: string, payload: object): Promise<unknown>;
  /** Sends one frame its items, planned for its document `doc`; resolves with what it did, or null when the
   *  frame is gone. */
  fill(tabId: number, frameId: number, doc: string, items: PlanItem[]): Promise<ItemResult[] | null>;
  /** The posting digested in the tab that opened this one / earlier in this tab (waiting for one in flight). */
  openerPosting(tabId: number): Promise<PostingRef | null>;
  ownPosting(tabId: number): Promise<PostingRef | null>;
  /** This tab's view changed. */
  changed(tabId: number): void;
  /** Auto-fill is on for this tab's site (the per-site setting; on by default). */
  autoFill(tabId: number): boolean;
  /** The tab was linked to this job (resume.ts learns its résumé's state). */
  linked?(tabId: number, job: AppJob): void;
  /** The tab's link was dropped (a relink, Change, another site): what record.ts kept of its form's steps goes. */
  unlinked?(tabId: number): void;
  /** Just before a plan (resume.ts: the résumé goes first when it is ready). May replace a frame's form with what
   *  the frame shows afterwards; never throws. */
  beforePlan?(tabId: number, job: AppJob, frames: Map<number, FormMessage>): Promise<void>;
}

interface Started { job_id: number; title?: string; company?: string; status?: string }
interface App {
  frames: Map<number, FormMessage>;
  /** The latest form message, for linking. */
  last?: FormMessage;
  /** undefined: not linked yet; null: nothing to link to on this page. */
  job?: AppJob | null;
  /** Bumped by relink(), so a link that was in flight meanwhile is not kept. */
  links: number;
  /** The link in flight for generation `links` (see linkTab). */
  linking?: { gen: number; done: Promise<LinkEnd> };
  view: AppView;
  stopped: boolean;
  running: boolean;
  force: boolean;
  /** Bumped by every form message; `seen` is the version the last cycle worked from. */
  version: number;
  seen: number;
  /** The job and questions of the last plan (see questions()). */
  planned: string;
  /** The site the tab's top frame shows (siteOf). */
  site?: string;
}

/** What a set of fields asks, whatever their IDs: each field's kind, label, section and options. */
export const questions = (fields: Field[]): string =>
  JSON.stringify(fields.map((f) => [f.kind, f.label, f.section ?? "", f.options ?? []]).map((q) => JSON.stringify(q)).sort());

export function toTabError(e: unknown): TabError {
  const err = e as HelperError;
  const code = err.code ?? (err.message === "helper_disconnected" ? "helper_disconnected" : "internal");
  return { code, message: err.message, ...(err.reset_at ? { reset_at: err.reset_at } : {}) };
}

/** Every frame's fields, top frame first. */
export function unionFields(frames: Map<number, FormMessage>): Field[] {
  return [...frames].sort(([a], [b]) => a - b).flatMap(([, m]) => m.fields);
}

/** Each item goes to the frame that reported its field; items for unknown fields are dropped. */
export function route(items: PlanItem[], frames: Map<number, FormMessage>): Map<number, PlanItem[]> {
  const frameOf = new Map<string, number>();
  for (const [frame, m] of frames) for (const f of m.fields) frameOf.set(f.id, frame);
  const out = new Map<number, PlanItem[]>();
  for (const item of items) {
    const frame = frameOf.get(item.id);
    if (frame === undefined) continue;
    if (!out.has(frame)) out.set(frame, []);
    out.get(frame)!.push(item);
  }
  return out;
}

const STATED = new Set<Source | undefined>(["profile", "answers", "resume"]);
/** The helper's refusal of a secret answer (a password, a government ID number, bank or card details): answers.py. */
const NEVER_SAVED = /\bnever saved\b/i;

/** The panel's counts and lists for a plan and what the frames did with it so far. Questions show at once;
 *  a fill counts once its frame reports it. A field the user edited counts nowhere. */
export function summarize(items: PlanItem[], fields: Field[], results: Map<string, ItemResult>):
  Pick<AppView, "counts" | "amber" | "red" | "questions"> {
  const byId = new Map(fields.map((f) => [f.id, f]));
  const view: Pick<AppView, "amber" | "red" | "questions"> = { amber: [], red: [], questions: [] };
  let filled = 0;
  for (const item of items) {
    const f = byId.get(item.id);
    const r = results.get(item.id);
    if (!f || r?.state === "user") continue;
    const at = { id: item.id, frame: f.frame, label: f.label || item.id };
    if (item.action === "ask_user") {
      view.questions.push({ id: item.id, frame: f.frame, kind: f.kind, question: item.question || at.label,
        ...(f.options?.length ? { options: f.options } : {}) });
    } else if (item.action === "fill" && (r?.state === "filled" || r?.state === "same")) {
      if (STATED.has(item.source)) filled++;
      else view.amber.push({ ...at, reason: item.reason || (item.source === "drafted" ? "drafted for this job" : "inferred") });
    } else if (item.action === "fill" && r?.state === "failed" && r.error !== "not found") {   // gone from the page
      view.red.push({ ...at, why: r.error || "value did not stick" });
    }
  }
  return { ...view, counts: { filled, amber: view.amber.length, red: view.red.length + view.questions.length } };
}

const blank = (autoFill: boolean, job?: AppJob): AppView => ({
  status: "idle", amber: [], red: [], questions: [], autoFill, ...(job ? { job } : {}),
});

export class AppSessions {
  private apps = new Map<number, App>();
  private starts = new Map<string, Promise<Started>>();

  constructor(private readonly deps: AppDeps) {}

  /** The panel's view of the tab. While no frame of it shows a form, a linked tab keeps its job's header and record
   *  (Mark applied: a review step or the page after a submit has no fields), until a relink, another site, Change or
   *  close; a tab with no job has none. */
  view(tabId: number): AppView | null {
    const app = this.apps.get(tabId);
    if (!app) return null;
    if (unionFields(app.frames).length) return app.view;
    return app.job ? { ...blank(app.view.autoFill, app.job), formless: true } : null;
  }

  /** The helper says the job's status is now `status` (Mark applied in My jobs, a confirmation): each tab linked to it
   *  shows it, and its start is asked again on the next link. */
  jobStatus(jobId: number, status: string): void {
    for (const [tabId, app] of this.apps) {
      if (app.job?.job_id !== jobId) continue;
      this.forgetStart(app.job.key);
      app.job = { ...app.job, status };
      this.set(tabId, app, { job: app.job });
    }
  }

  /** A frame of the tab reports its form's fields (a new form or a new page of one). */
  onForm(tabId: number, frameId: number, m: FormMessage): Promise<void> {
    let app = this.apps.get(tabId);
    if (!app) {
      app = { frames: new Map(), links: 0, view: blank(this.deps.autoFill(tabId)), stopped: false, running: false,
        force: false, version: 0, seen: 0, planned: "" };
      this.apps.set(tabId, app);
    }
    app.frames.set(frameId, m);
    app.last = m;
    app.version++;
    return this.pump(tabId, app);
  }

  /** The Fill button (auto-fill off). */
  fillNow(tabId: number): Promise<void> {
    const app = this.apps.get(tabId);
    if (!app) return Promise.resolve();
    app.force = true;
    app.version++;
    return this.pump(tabId, app);
  }

  /** A frame loaded a new document (no frame, or the top one: the whole tab did). Its fields are gone and its
   *  questions get planned again (a new document starts empty); the job link stays, and a tab that had nothing
   *  to link to tries again on its next form. */
  dropFrames(tabId: number, frameId?: number, url?: string): void {
    const app = this.apps.get(tabId);
    if (!app) return;
    app.planned = "";
    if (frameId === undefined || frameId === 0) {
      // another site's page (not a step of the same one) is another application: it links again, in the normal order
      const site = url ? siteOf(url) : undefined, was = app.site ?? (app.last ? siteOf(app.last.url) : undefined);
      if (site && was && site !== was) { app.job = undefined; app.links++; app.version++; this.deps.unlinked?.(tabId); }
      if (site) app.site = site;
      app.frames.clear();
      app.stopped = false;
      if (app.job === null) app.job = undefined;
      app.view = blank(app.view.autoFill, app.job ?? undefined);
      this.deps.changed(tabId);
    } else {
      app.frames.delete(frameId);
    }
  }

  /** The tab started reading a posting (perhaps another one): while it shows a form it links again at once
   *  (after that digest), even while a fill is running, and a link in flight now is dropped. A form of another
   *  job is then planned again. */
  relink(tabId: number): Promise<void> {
    const app = this.apps.get(tabId);
    if (!app) return Promise.resolve();
    app.job = undefined;
    app.links++;
    app.version++;
    this.deps.unlinked?.(tabId);
    if (unionFields(app.frames).length) void this.linkTab(tabId, app);
    return this.pump(tabId, app);
  }

  /** The panel's Change: the tab applies for the job with this key (a saved or applying job) from now on. Like a
   *  relink it drops a link in flight (so does a relink that comes meanwhile, which then decides); the tab's form
   *  is planned again for the new job once it has started. A start that fails keeps the tab's job and shows the error. */
  change(tabId: number, key: string): Promise<LinkEnd> {
    const app = this.apps.get(tabId);
    if (!app) return Promise.resolve("dropped");
    const was = app.job;
    app.job = undefined;
    app.links++;
    app.version++;
    this.deps.unlinked?.(tabId);
    const gen = app.links;
    this.forgetStart(key);
    this.set(tabId, app, { status: "linking", error: undefined });
    const done = this.start(key).then((s): LinkEnd => {
      if (gen !== app.links) return "dropped";
      const job: AppJob = { job_id: s.job_id, key, title: s.title, company: s.company, ...(s.status ? { status: s.status } : {}) };
      app.job = job;
      app.linking = undefined;
      app.planned = "";
      app.stopped = false;
      app.view = { ...blank(app.view.autoFill, job), status: "idle" };
      this.deps.changed(tabId);
      this.deps.linked?.(tabId, job);
      return "linked";
    }, (e): LinkEnd => {
      if (gen !== app.links) return "dropped";
      app.job = was;
      app.linking = undefined;
      this.set(tabId, app, { status: "error", error: toTabError(e) });
      return "failed";
    });
    app.linking = { gen, done };
    void this.pump(tabId, app);   // plans the form for the new job as soon as it is linked
    return done;
  }

  remove(tabId: number): void {
    this.apps.delete(tabId);
  }

  /** The tab's job and its frames' forms, for the résumé (resume.ts). */
  job(tabId: number): AppJob | undefined {
    return this.apps.get(tabId)?.job ?? undefined;
  }

  frames(tabId: number): Map<number, FormMessage> | undefined {
    return this.apps.get(tabId)?.frames;
  }

  /** Changes the tab's view outside a plan (fields put back after a résumé parser). */
  amend(tabId: number, fn: (view: AppView) => AppView): void {
    const app = this.apps.get(tabId);
    if (app) this.set(tabId, app, fn(app.view));
  }

  /** Forgets the start of a job's key (the job's status changed), so the next link asks the helper again. */
  forgetStart(key: string): void {
    this.starts.delete(key);
  }

  /** start_application once per key (an Apply click on the posting starts it before the form loads). */
  start(key: string): Promise<Started> {
    let p = this.starts.get(key);
    if (!p) {
      p = this.deps.ask("start_application", { key }) as Promise<Started>;
      this.starts.set(key, p);
      p.catch(() => this.starts.delete(key));
    }
    return p;
  }

  /** Field fix for a frame of the tab, with the tab's job: while the tab is (re)linking, it waits for that link
   *  (joining it, or starting it); no job, no actions. */
  async fieldFix(tabId: number, req: FixRequest): Promise<FixAction[]> {
    const app = this.apps.get(tabId);
    if (!app) return [];
    for (let i = 0; i < 3 && app.job === undefined && unionFields(app.frames).length; i++) {
      if (await this.linkTab(tabId, app) !== "dropped") break;
    }
    const job = app.job;
    if (!job) return [];
    const r = (await this.deps.ask("field_fix", { job_id: job.job_id, field: req.field, html: req.html, target: req.target,
      attempts: req.attempts })) as { actions?: FixAction[] };
    return Array.isArray(r?.actions) ? r.actions : [];
  }

  /** The user answered one of the tab's questions: saves it to the answers bank, then fills the field in its
   *  frame at once. The frame is looked up, with its document, before saving; if it shows another document
   *  afterwards (or no longer exists) the answer is still saved but nothing is filled, since its field IDs
   *  mean other fields now. */
  async answer(tabId: number, a: AnswerRequest): Promise<AnswerOutcome> {
    const app = this.apps.get(tabId);
    const job = app?.job;
    if (!app || !job) return { saved: false, filled: false, error: "this tab has no application" };
    if (app.view.answering?.includes(a.field_id)) return { saved: false, filled: false, error: "already answering" };
    let frame: number | undefined;
    for (const [n, m] of app.frames) if (m.fields.some((f) => f.id === a.field_id)) frame = n;
    const doc = frame === undefined ? undefined : app.frames.get(frame)?.doc;
    const answering = (on: boolean): void => {
      const ids = (app.view.answering ?? []).filter((id) => id !== a.field_id);
      this.set(tabId, app, { answering: on ? [...ids, a.field_id] : ids });
    };
    answering(true);
    try {
      await this.deps.ask("answer", { job_id: job.job_id, ...a });
    } catch (e) {
      const t = toTabError(e);
      const error = t.message.startsWith(`${t.code}: `) ? t.message.slice(t.code.length + 2) : t.message;
      answering(false);
      if (t.code === "bad_request" && NEVER_SAVED.test(error)) {   // a password, an ID number, bank or card details
        const q = app.view.questions.find((x) => x.id === a.field_id);
        this.set(tabId, app, { notice: error.charAt(0).toUpperCase() + error.slice(1),
          questions: app.view.questions.filter((x) => x.id !== a.field_id),
          red: q ? [...app.view.red, { id: q.id, frame: q.frame, label: q.question, why: "fill it in yourself; it is never saved" }]
            : app.view.red });
      } else {
        this.set(tabId, app, { notice: `Couldn't save: ${error}` });
      }
      return { saved: false, filled: false, error };
    }
    const item: PlanItem = { id: a.field_id, action: "fill", value: a.answer, source: "answers" };
    const result = frame !== undefined && app.frames.get(frame)?.doc === doc
      ? ((await this.deps.fill(tabId, frame, doc!, [item]).catch(() => null)) ?? [])[0] : undefined;
    const ok = result?.state === "filled" || result?.state === "same";
    // Counts change only while the question is still listed, so one answer is never counted twice.
    const q = app.view.questions.find((x) => x.id === a.field_id);
    const view: AppView = { ...app.view, questions: app.view.questions.filter((x) => x.id !== a.field_id),
      answering: (app.view.answering ?? []).filter((id) => id !== a.field_id) };
    const counts = view.counts && { ...view.counts };
    if (counts && q) {
      counts.red = Math.max(0, counts.red - 1);   // it was one of the questions "for you"
      if (ok) counts.filled++;
    }
    delete view.notice;
    if (result && result.state === "failed" && q) {   // the frame was there but the answer did not go in
      view.red = [...view.red, { id: q.id, frame: q.frame, label: q.question, why: result.error || "value did not stick" }];
      if (counts) counts.red++;
    } else if (!result) {
      view.notice = "Saved — the form changed, so it wasn't filled";
    }
    if (counts) view.counts = counts;
    this.set(tabId, app, view);
    return { saved: true, filled: ok };
  }

  /** Links the tab: one link per relink generation, shared by the pump, relink and field fix. "dropped": a
   *  relink came meanwhile (its own link decides); "failed": the error is shown, and the next form tries again. */
  private linkTab(tabId: number, app: App): Promise<LinkEnd> {
    if (app.job !== undefined) return Promise.resolve("linked");
    if (app.linking?.gen === app.links) return app.linking.done;
    const gen = app.links;
    this.set(tabId, app, { status: "linking", error: undefined });
    const done = this.link(tabId, app.last!).then((job): LinkEnd => {
      if (gen !== app.links) return "dropped";
      app.job = job;
      app.linking = undefined;
      this.set(tabId, app, job ? { status: "idle", job } : { status: "unlinked" });
      if (job) this.deps.linked?.(tabId, job);
      return "linked";
    }, (e): LinkEnd => {
      if (gen !== app.links) return "dropped";
      app.linking = undefined;   // the next form links again
      this.set(tabId, app, { status: "error", error: toTabError(e) });
      return "failed";
    });
    app.linking = { gen, done };
    return done;
  }

  private set(tabId: number, app: App, patch: Partial<AppView>): void {
    app.view = { ...app.view, ...patch };
    this.deps.changed(tabId);
  }

  private async pump(tabId: number, app: App): Promise<void> {
    if (app.running) return;
    app.running = true;
    try {
      do await this.cycle(tabId, app);
      while (app.seen !== app.version && this.apps.get(tabId) === app);   // forms that came in meanwhile
    } finally {
      app.running = false;
    }
  }

  private async cycle(tabId: number, app: App): Promise<void> {
    app.seen = app.version;
    if (!unionFields(app.frames).length) {   // the forms went away: nothing to link or fill; the panel shows the job only
      this.deps.changed(tabId);
      return;
    }
    // relinked meanwhile ("dropped"): the pump runs this again; failed: the error shows until the next form
    if (app.job === undefined && await this.linkTab(tabId, app) !== "linked") return;
    const job = app.job;
    if (!job) return;
    if (APPLIED_STATUSES.includes(job.status ?? "")) {   // nothing left to fill (Workday's Candidate Home after a submit)
      app.view = blank(app.view.autoFill, job);
      this.deps.changed(tabId);
      return;
    }
    const force = app.force;
    app.force = false;
    if (!force && !this.deps.autoFill(tabId)) {
      this.set(tabId, app, { status: "ready", autoFill: false });
      return;
    }
    if (!app.view.autoFill && this.deps.autoFill(tabId)) app.view = { ...app.view, autoFill: true };   // switched on since
    const password = [...app.frames.values()].some((m) => m.has_password);
    if (app.stopped && password) return;
    app.stopped = false;
    app.seen = app.version;   // the fields planned now are the latest
    // the same questions for another job, or in another document (a reload), are planned again
    const key = (frames: Map<number, FormMessage>): string => [job.key,
      [...frames].map(([frame, m]) => `${frame}:${m.doc}`).sort().join(" "), questions(unionFields(frames))].join("\n");
    if (!unionFields(app.frames).length || (key(app.frames) === app.planned && !force)) return;
    this.set(tabId, app, { status: "reading", error: undefined });
    await this.deps.beforePlan?.(tabId, job, app.frames);
    const planned = new Map(app.frames);   // each frame's document as planned
    const fields = unionFields(planned);
    const asked = key(planned);
    if (!fields.length) {   // the form went away while the résumé went in
      this.set(tabId, app, { status: "idle" });
      return;
    }
    // a Change or a relink while Claude planned: the plan is for a job the tab no longer applies for (the pump goes on
    // with the tab's job now); the tab closed: nothing to show
    const stale = (): boolean => app.job !== job || this.apps.get(tabId) !== app;
    let items: PlanItem[];
    try {
      const r = (await this.deps.ask("fill_plan", { job_id: job.job_id, fields, has_password: password })) as { items?: PlanItem[] };
      if (stale()) return;
      const cover = new Set(fields.filter(isCoverField).map((f) => f.id));   // the cover letter flow owns that field
      items = (r?.items ?? []).filter((i) => !cover.has(i.id));
      // planned only while every frame still shows the planned document; else the next cycle plans the new one
      if ([...planned].every(([frame, m]) => app.frames.get(frame)?.doc === m.doc)) app.planned = asked;
    } catch (e) {
      if (stale()) return;
      const err = toTabError(e);
      if (err.code === "not_application_form") {
        app.stopped = true;
        app.view = blank(app.view.autoFill, job);
        this.deps.changed(tabId);
      } else {
        this.set(tabId, app, { status: "error", error: err });
      }
      return;
    }
    // only the frames still showing the documents planned (their IDs mean other fields in another one); none: the top
    // frame navigated, and the pump plans what the tab shows now
    const shown = new Map([...planned].filter(([frame, m]) => app.frames.get(frame)?.doc === m.doc));
    if (!shown.size) return;
    const now = unionFields(shown), ids = new Set(now.map((f) => f.id));
    items = items.filter((i) => ids.has(i.id));
    const results = new Map<string, ItemResult>();
    const total = items.filter((i) => i.action === "fill").length;
    this.set(tabId, app, { status: "filling", total, ...summarize(items, now, results) });
    await Promise.all([...route(items, shown)].map(async ([frame, mine]) => {
      const doc = shown.get(frame)!.doc;
      if (app.frames.get(frame)?.doc !== doc || stale()) return;   // another document now, or another job
      const done = await this.deps.fill(tabId, frame, doc, mine).catch(() => null);
      for (const r of done ?? []) results.set(r.id, r);
      if (!stale()) this.set(tabId, app, summarize(items, now, results));
    }));
    if (!stale()) this.set(tabId, app, { status: "done" });
  }

  /** The posting the user applies to: one this tab digested itself, else what its opener showed when it opened,
   *  else a saved job the helper finds, else a digest of the application page. */
  private async link(tabId: number, m: FormMessage): Promise<AppJob | null> {
    const ref = await this.deps.ownPosting(tabId) ?? await this.deps.openerPosting(tabId)
      ?? await this.helperLink(m) ?? await this.digestPage(m);
    if (!ref) return null;
    const s = await this.start(ref.key);
    return { job_id: s.job_id, key: ref.key, title: s.title ?? ref.title, company: s.company ?? ref.company,
      ...(s.status ? { status: s.status } : {}) };
  }

  private async helperLink(m: FormMessage): Promise<PostingRef | null> {
    const r = (await this.deps.ask("link", { url: m.url, title: m.title, headings: m.headings, text: m.text })) as
      { found?: boolean; key?: string };
    return r?.found && r.key ? { key: r.key } : null;
  }

  private async digestPage(m: FormMessage): Promise<PostingRef | null> {
    if (!m.text?.trim()) return null;   // nothing of the page's own besides the form: nothing to digest
    const r = (await this.deps.ask("digest", { url: m.url, text: m.text, jsonld: m.jsonld, selected_hint: null })) as DigestResult;
    return r?.found ? { key: r.key, title: r.digest?.title, company: r.digest?.company } : null;
  }
}
