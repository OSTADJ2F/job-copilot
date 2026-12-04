import type { Behaviour } from "../shared/settings";
import { APPLIED_STATUSES } from "../shared/status";
import { fillable, isNeeds, tickable } from "../shared/badges";
import type {
  ActivityMessage, AnswerOutcome, AnswerRequest, AppJob, AppView, DescribeReply, Field, FieldEntry, FixAction, FixRequest, FormView,
  FrameCommand, FrameForm, ItemResult, LauncherState, PlanItem, RunView, ScanReply, SignalMessage, Source, TabError, UserCommand,
} from "../shared/types";
import { isCoverField } from "./cover-fields";
import type { Ledger } from "./ledger";
import type { Linking } from "./linking";
import { decide, type Command, type PolicyEvent } from "./policy";
import { siteOf } from "./site-identity";
import { toTabError } from "./util";

/*
 * Runs a tab's form (spec §5.3). Frames only signal what their form looks like; the policy turns that, and the user's
 * clicks, into commands — scan, suggest, fill — which run here one chain at a time per tab, against the field
 * ledger. A page change never plans or fills again a field already handled: fields added to a form are scanned and
 * suggested on their own, and only the automatic fill of new suggestions follows. Stop ends the chain, aborts the
 * frames' fills and drops a suggestion that comes back later; typing in the form pauses a fill (pauseWhenTyping).
 * Everything outside comes in through OrchDeps, so this runs in tests.
 */

export interface OrchDeps {
  ask(type: string, payload: object): Promise<unknown>;
  /** A command to one frame: its reply, or null when the frame is gone. */
  toFrame(tabId: number, frameId: number, cmd: FrameCommand): Promise<unknown>;
  behaviour(tabId: number): Behaviour;
  paused(tabId: number): boolean;
  /** A field the user's categories or rules keep out of bulk and automatic fills. */
  skip(tabId: number, e: FieldEntry): boolean;
  /** A field the user's rules say to always ask about: it becomes a question, and Claude is not asked for it. */
  asks?(tabId: number, e: FieldEntry): boolean;
  ledger: Ledger;
  linking: Linking;
  changed(tabId: number): void;
  /** What ran, and what set it off ("you clicked Scan", "Auto mode", "new fields appeared"). */
  log(tabId: number, text: string, why: string): void;
  /** Just before a suggest (the résumé may go in first; the cover letter starts). May replace a frame's form in
   *  `frames` with what the frame shows afterwards; never throws. */
  /** `paused`: the tab is paused, so nothing automatic writes to the page (no résumé or cover letter attached). */
  beforeSuggest?(tabId: number, job: AppJob, frames: Map<number, FrameForm>, paused: boolean): Promise<void>;
  attachResume?(tabId: number): Promise<void>;
  deliverCover?(tabId: number): Promise<void>;
}

/** One chain of commands: what set it off, and whether it was stopped. */
interface Chain { user: boolean; origin: "form" | "fresh"; frames?: number[]; why: string; stopped: boolean; replaceSite?: boolean }
interface Run {
  id: number; kind: RunView["kind"]; ids: string[]; done: number; total: number; frames: Set<number>; chain: Chain;
  explicit: boolean; auto: boolean; paused?: boolean;
}
interface Tab {
  /** Each frame's last signal (its document, and whether it shows a form). */
  signals: Map<number, SignalMessage>;
  /** The top frame's page, as linking reads it. */
  page?: DescribeReply;
  run?: Run;
  chain?: Chain;
  queue: Promise<void>;
  error?: TabError;
  /** The helper refused the form (a password field): nothing is suggested while a frame shows a password. */
  notAForm: boolean;
  /** The last suggest found no job to link to. */
  unlinked: boolean;
  /** Changes to the panel's view from outside (fields put back after a résumé parser). */
  amends: ((v: AppView) => AppView)[];
  notice?: string;
  answering: string[];
  site?: string;
  restored?: Promise<void>;
  /** Choose-fields mode (spec §6.3): the page's badges carry ticks. */
  choosing?: boolean;
}

const STATED = new Set<Source | undefined>(["profile", "answers", "resume"]);
/** What the user clicked, by the button's name. */
const BUTTONS: Partial<Record<UserCommand["action"], string>> = {
  scan: "Scan", scan_fresh: "Scan new", suggest: "Suggest", fill: "Fill", fill_selected: "Fill selected", fill_all: "Fill all",
  undo: "Undo", undo_last: "Undo", skip: "Skip", include: "Include", select: "Select", unselect: "Unselect", edit: "Edit",
};
/** A field as the activity log names it. */
const label = (e: FieldEntry | undefined): string => `"${e?.field.label || e?.id || "a field"}"`;
/** The helper's refusal of a secret answer (a password, a government ID number, bank or card details): answers.py. */
const NEVER_SAVED = /\bnever saved\b/i;
const NO_PAGE: DescribeReply = { doc: "", url: "", title: "", headings: [], text: "", jsonld: [], has_password: false };

export class Orchestrator {
  private tabs = new Map<number, Tab>();
  private lastRun = 0;

  constructor(private readonly deps: OrchDeps) {}

  private tab(tabId: number): Tab {
    let t = this.tabs.get(tabId);
    if (!t) {
      t = { signals: new Map(), queue: Promise.resolve(), notAForm: false, unlinked: false, amends: [], answering: [] };
      t.restored = this.deps.ledger.restore(tabId).catch(() => {});
      this.tabs.set(tabId, t);
    }
    return t;
  }

  tabIds(): number[] { return [...this.tabs.keys()]; }

  /** Run IDs grow across worker restarts too (a frame may still know an older run). */
  private nextRun(): number {
    this.lastRun = Math.max(this.lastRun + 1, Date.now());
    return this.lastRun;
  }

  private alive(tabId: number, t: Tab): boolean { return this.tabs.get(tabId) === t; }

  /** Chains run one at a time per tab. */
  private enqueue(tabId: number, t: Tab, work: () => Promise<void>): Promise<void> {
    const r = t.queue.then(async () => { await t.restored; if (this.alive(tabId, t)) await work(); });
    t.queue = r.catch((e) => console.debug("Job Copilot: a command failed", e));
    return t.queue;
  }

  private chain(t: Tab, c: Omit<Chain, "stopped">): Chain {
    const chain: Chain = { ...c, stopped: false };
    t.chain = chain;
    return chain;
  }

  // ---- what comes in

  /** A frame says what its form looks like now. */
  onSignal(tabId: number, frameId: number, s: SignalMessage): Promise<void> {
    const t = this.tab(tabId);
    return this.enqueue(tabId, t, async () => {
      const l = this.deps.ledger;
      const prev = t.signals.get(frameId);
      const newDoc = !!prev && prev.doc !== s.doc;
      if (newDoc) l.dropFrame(tabId, frameId);
      t.signals.set(frameId, s);
      if (frameId === 0 && s.url) t.site ??= siteOf(s.url);
      if (!s.form) { this.deps.changed(tabId); return; }
      const had = !!prev && prev.form && !newDoc;
      const known = l.all(tabId).some((e) => e.frame === frameId);
      let ev: PolicyEvent | undefined;
      if (!had || (s.kept === 0 && s.fresh > 0)) {
        // the next step of the form in the same document, or the form rendered again: none of the fields listed is
        // on the page any more, so they leave the list (Manual scans nothing by itself); a field rendered again
        // gets back what the ledger knew of it (by signature) when it is scanned
        if (had && known) l.setAside(tabId, frameId);
        if (!had || known) await this.describe(tabId, t);
        ev = { kind: "form_seen", fresh: s.fresh || s.fields };
      } else if (s.fresh > 0 && s.kept > 0) {
        ev = { kind: "fields_added", fresh: s.fresh };
      }
      this.deps.changed(tabId);
      if (!ev) return;
      const form = ev.kind === "form_seen";
      await this.dispatch(tabId, t, ev, this.chain(t, { user: false, origin: form ? "form" : "fresh", frames: [frameId],
        why: form ? "a form appeared" : "new fields appeared" }));
    });
  }

  /** The user's command (the panel, the page's own controls, a shortcut). */
  command(tabId: number, c: UserCommand): Promise<void> {
    const t = this.tab(tabId);
    const l = this.deps.ledger;
    const why = `you clicked ${BUTTONS[c.action] ?? c.action.replace(/_/g, " ")}`;
    switch (c.action) {
      case "stop": this.stop(tabId); return Promise.resolve();
      case "undo": case "undo_last": {
        const last = l.lastRun(tabId);
        const ids = c.action === "undo" ? c.ids ?? [] : last === undefined ? [] : l.idsOfRun(tabId, last);
        return this.enqueue(tabId, t, () => this.undo(tabId, ids, why));
      }
      case "resume": return this.resume(tabId);
      case "skip": case "include":
        for (const id of c.ids ?? []) l.patch(tabId, id, { skipped: c.action === "skip" });
        this.deps.changed(tabId);
        return Promise.resolve();
      case "select": case "unselect": {
        // no IDs: every field a tick fits (the launcher's All and None)
        const ids = c.ids ?? (this.deps.ledger.view(tabId).entries.filter((e) => tickable(e) && !e.skipped).map((e) => e.id));
        for (const id of ids) l.patch(tabId, id, { selected: c.action === "select" });
        this.deps.changed(tabId);
        return Promise.resolve();
      }
      case "choose_on": case "choose_off":
        t.choosing = c.action === "choose_on";
        this.deps.changed(tabId);
        return Promise.resolve();
      case "edit": {
        const e = c.ids?.[0] === undefined ? undefined : l.get(tabId, c.ids[0]);
        if (e && c.value !== undefined && e.status !== "left") {   // a field left alone on purpose takes no value
          l.patch(tabId, e.id, { suggestion: { ...(e.suggestion ?? {}), value: c.value, edited: true },
            ...(e.status === "filled" ? {} : { status: "suggested" }) });
          this.deps.changed(tabId);
        }
        return Promise.resolve();
      }
      case "fill":
        if (!this.deps.behaviour(tabId).enabled) return Promise.resolve();   // an Off site: nothing read, nothing asked
        return this.enqueue(tabId, t, async () => {
          const ch = this.chain(t, { user: true, origin: "form", why });
          const ids = c.ids ?? [];
          // a field the page's badge tagged before any scan: read it (that field only) in its frame first
          const unknown = ids.filter((id) => !l.get(tabId, id));
          if (unknown.length && c.frame !== undefined) await this.scanIds(tabId, t, c.frame, unknown, ch);
          const missing = ids.filter((id) => { const e = l.get(tabId, id); return e && e.suggestion?.value === undefined; });
          if (missing.length) await this.suggest(tabId, t, missing, ch);   // one field with no suggestion yet: suggest it first
          await this.dispatch(tabId, t, { kind: "user", action: "fill", ids }, ch);
        });
      case "scan": case "scan_fresh": case "suggest": case "fill_selected": case "fill_all": {
        const action = c.action;
        return this.enqueue(tabId, t, () => this.dispatch(tabId, t,
          { kind: "user", action, ...(c.ids ? { ids: c.ids } : {}), ...(c.replaceSite ? { replaceSite: true } : {}) },
          this.chain(t, { user: true, origin: action === "scan_fresh" ? "fresh" : "form", why, replaceSite: !!c.replaceSite })));
      }
      default:
        return Promise.resolve();
    }
  }

  /** Undo: each filled field's frame writes back what the field held before; a field the user changed since stays
   *  theirs. */
  private async undo(tabId: number, ids: string[], why: string): Promise<void> {
    const l = this.deps.ledger;
    const frames = l.frames(tabId);
    const byFrame = new Map<number, FieldEntry[]>();
    for (const id of ids) {
      const e = l.get(tabId, id);
      if (!e?.written || e.status !== "filled" || frames?.get(e.frame)?.doc !== e.doc) continue;
      byFrame.set(e.frame, [...(byFrame.get(e.frame) ?? []), e]);
    }
    const undone: string[] = [];
    for (const [frame, list] of byFrame) {
      const res = await this.deps.toFrame(tabId, frame,
        { kind: "undo", doc: list[0].doc, items: list.map((e) => ({ id: e.id, before: e.written!.before })) }).catch(() => null);
      for (const r of Array.isArray(res) ? res as { id: string; ok: boolean; error?: string }[] : []) {
        if (r.ok) undone.push(r.id);
        else l.patch(tabId, r.id, { ...(r.error === "you changed it since" ? { owner: "user" as const } : {}), error: r.error ?? "couldn't undo" });
      }
    }
    if (!byFrame.size) return;
    l.undone(tabId, undone);
    this.deps.log(tabId, `Undid ${undone.length} field${undone.length === 1 ? "" : "s"}`, why);
    this.deps.changed(tabId);
  }

  /** Stop: the chain ends, the frames abort its fill, a suggestion that comes back later is dropped. */
  stop(tabId: number): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    if (t.chain) t.chain.stopped = true;
    const run = t.run;
    if (run) {
      for (const f of new Set([...run.frames, ...t.signals.keys()])) void this.deps.toFrame(tabId, f, { kind: "abort", run: run.id });
      if (run.paused) t.run = undefined;
      this.deps.log(tabId, "Stopped", "you clicked Stop");
    }
    this.deps.changed(tabId);
  }

  /** A paused fill goes on with the fields it had not filled yet (never one the user took meanwhile). */
  resume(tabId: number): Promise<void> {
    const t = this.tabs.get(tabId);
    const run = t?.run;
    if (!t || !run?.paused) return Promise.resolve();
    return this.enqueue(tabId, t, async () => {
      if (t.run === run) t.run = undefined;
      const l = this.deps.ledger;
      const ids = run.ids.filter((id) => { const e = l.get(tabId, id); return !!e && e.status !== "filled" && e.owner !== "user"; });
      await this.fill(tabId, t, ids, run.explicit, run.auto,
        this.chain(t, { user: true, origin: run.chain.origin, why: "you clicked Resume", replaceSite: run.chain.replaceSite }));
    });
  }

  /** The Stop shortcut: a running fill pauses (Resume goes on with the rest), a paused one resumes; a scan or a suggest
   *  stops. */
  stopOrResume(tabId: number): Promise<void> {
    const t = this.tabs.get(tabId);
    const run = t?.run;
    if (!t || !run) return Promise.resolve();
    if (run.paused) return this.resume(tabId);
    if (run.kind !== "fill") { this.stop(tabId); return Promise.resolve(); }
    run.paused = true;
    run.chain.stopped = true;
    for (const f of run.frames) void this.deps.toFrame(tabId, f, { kind: "abort", run: run.id });
    this.deps.log(tabId, "Paused filling", "you pressed the Stop shortcut");
    this.deps.changed(tabId);
    return Promise.resolve();
  }

  /** The frames of the tab that have said what they show (the top frame first). */
  frameIds(tabId: number): number[] {
    return [...new Set([0, ...(this.tabs.get(tabId)?.signals.keys() ?? [])])];
  }

  /** Fields a frame tagged that the ledger does not know yet (a right-click, the focused field): read them now. */
  learn(tabId: number, frame: number, ids: string[]): Promise<void> {
    const t = this.tab(tabId);
    const l = this.deps.ledger;
    const unknown = ids.filter((id) => !l.get(tabId, id));
    if (!unknown.length || !this.deps.behaviour(tabId).enabled) return Promise.resolve();
    return this.enqueue(tabId, t, () => this.scanIds(tabId, t, frame, unknown, this.chain(t, { user: true, origin: "form", why: "you asked for this field" })));
  }

  /** The user typed or clicked in the form: that field is theirs; a fill running now pauses (pauseWhenTyping). */
  onActivity(tabId: number, frameId: number, m: ActivityMessage): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    const l = this.deps.ledger;
    if (m.id && !m.focus) {
      const e = l.get(tabId, m.id);
      if (e && e.frame === frameId && e.doc === m.doc && e.owner !== "user") l.patch(tabId, e.id, { owner: "user" });
    }
    const run = t.run;
    if (run?.kind === "fill" && !run.paused && this.deps.behaviour(tabId).pauseWhenTyping) {
      run.paused = true;
      run.chain.stopped = true;
      for (const f of run.frames) void this.deps.toFrame(tabId, f, { kind: "abort", run: run.id });
      this.deps.log(tabId, "Paused filling", "you typed in the form");
    }
    this.deps.changed(tabId);
  }

  /** The settings changed: an automatic chain the tab's behaviour no longer allows stops. */
  onSettings(tabId: number): void {
    const t = this.tabs.get(tabId);
    const run = t?.run, c = t?.chain;
    if (!t || !run || !c || c.user || run.paused || c.stopped) return;
    const b = this.deps.behaviour(tabId);
    const allowed = b.enabled && !this.deps.paused(tabId) && (
      run.kind === "fill" ? b.fill === "auto"
        : run.kind === "suggest" ? b.suggest === "auto"
          : c.origin === "form" ? b.scan === "auto" : b.pageChanges === "suggest" || b.pageChanges === "fill");
    if (!allowed) this.stop(tabId);
  }

  /** A frame loaded a new document (the top frame: the whole tab did). Its fields go; another site links again. */
  onNavigated(tabId: number, frameId?: number, url?: string): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    const l = this.deps.ledger;
    if (frameId === undefined || frameId === 0) {
      const site = url ? siteOf(url) : undefined;
      if (site && t.site && site !== t.site) this.deps.linking.relink(tabId);
      if (site) t.site = site;
      if (t.chain) t.chain.stopped = true;
      t.run = undefined;
      t.signals.clear();
      t.page = undefined;
      t.amends = [];
      t.error = undefined;
      t.notAForm = false;
      t.unlinked = false;
      t.notice = undefined;
      l.dropFrame(tabId);
    } else {
      t.signals.delete(frameId);
      l.dropFrame(tabId, frameId);
    }
    this.deps.changed(tabId);
  }

  /** The résumé or cover letter became ready: the policy says whether it goes in by itself. */
  onEvent(tabId: number, e: Extract<PolicyEvent, { kind: "resume_ready" | "cover_ready" }>): Promise<void> {
    const t = this.tabs.get(tabId);
    if (!t) return Promise.resolve();
    return this.enqueue(tabId, t, () => this.dispatch(tabId, t, e,
      { user: false, origin: "form", why: e.kind === "resume_ready" ? "the résumé is ready" : "the cover letter is ready", stopped: false }));
  }

  /** The panel's Change: the tab applies for the job with this key; what was suggested for the old one is asked again. */
  async change(tabId: number, key: string): Promise<"linked" | "failed" | "dropped"> {
    const t = this.tabs.get(tabId);
    if (!t) return "dropped";
    const r = await this.deps.linking.change(tabId, key, (e) => { t.error = toTabError(e); });
    if (r === "linked") { t.error = undefined; await this.resuggest(tabId, true, "you changed the job"); }
    this.deps.changed(tabId);
    return r;
  }

  /** The tab read another posting: it links again, and what was suggested is asked again for the job it links to. An
   *  application that had not started only matches again: it starts at the user's first action (or with scan auto). */
  relink(tabId: number): Promise<void> {
    const started = !!this.deps.linking.job(tabId);
    this.deps.linking.relink(tabId);
    return this.resuggest(tabId, false, "another posting was read", started);
  }

  private resuggest(tabId: number, user: boolean, why: string, started = true): Promise<void> {
    const t = this.tabs.get(tabId);
    if (!t) return Promise.resolve();
    if (t.chain) t.chain.stopped = true;   // a suggest in flight is for the old job
    return this.enqueue(tabId, t, async () => {
      const l = this.deps.ledger;
      const ids: string[] = [];
      for (const e of l.all(tabId)) {
        // what was suggested, asked or left for the old job is asked again (the résumé field goes in for the new one)
        if (e.status === "suggested" || e.status === "question" || e.status === "left") l.patch(tabId, e.id, { status: "scanned", suggestion: undefined });
        else if (e.status !== "scanned") continue;
        ids.push(e.id);
      }
      t.unlinked = false;
      if (![...t.signals.values()].some((s) => s.form)) return;   // no form now: the next one links
      // the tab links again at once (its header, résumé and record follow the new job), then asks what is left
      const b = this.deps.behaviour(tabId);
      if (!user && !started && b.scan !== "auto") {   // not started: a match changes nothing
        if (t.page) await this.deps.linking.match(tabId, t.page).catch(() => null);
        return;
      }
      try {
        if (!await this.deps.linking.start(tabId, t.page ?? NO_PAGE, user || b.scan === "auto")) t.unlinked = true;
      } catch (e) {
        t.error = toTabError(e);
        return;
      } finally {
        this.deps.changed(tabId);
      }
      if (ids.length) await this.dispatch(tabId, t, { kind: "scan_done", ids, origin: "form", user },
        this.chain(t, { user, origin: "form", why }));
    });
  }

  remove(tabId: number): void {
    const t = this.tabs.get(tabId);
    if (t?.chain) t.chain.stopped = true;
    this.tabs.delete(tabId);
    this.deps.ledger.remove(tabId);
    this.deps.linking.remove(tabId);
  }

  /** The user's submit in a frame. The fields its passive scan read that the ledger has not seen go in (an application
   *  filled by hand, never scanned), before anything is awaited: the record finds the document at once. Then the
   *  application starts, if it has not, without tailoring (it is sent) and with a digest of the page when nothing
   *  matches. Resolves with the tab's job (null: none). */
  async submitted(tabId: number, frameId: number, m: { doc: string; url: string; scanned?: Field[] }): Promise<AppJob | null> {
    const t = this.tab(tabId);
    const l = this.deps.ledger;
    if (m.scanned?.length) {
      let prev = l.frames(tabId)?.get(frameId);
      if (prev && prev.doc !== m.doc) { l.dropFrame(tabId, frameId); prev = undefined; }
      const known = new Set(prev?.fields.map((f) => f.id) ?? []);
      const unseen = m.scanned.filter((f) => !known.has(f.id));
      if (unseen.length) {
        const base = prev ?? { title: "", headings: [], text: "", jsonld: [], has_password: false };
        l.upsert(tabId, { ...base, doc: m.doc, frame: frameId, url: m.url, fields: unseen }, "fresh", this.skipper(tabId));
        this.deps.changed(tabId);
      }
    }
    const job = this.deps.linking.job(tabId);
    if (job) return job;
    if (!t.page) await this.describe(tabId, t);
    return this.deps.linking.start(tabId, t.page ?? NO_PAGE, true, false).catch(() => null);
  }

  /** Changes the tab's panel view outside a run (fields put back after a résumé parser), until the tab navigates. */
  amend(tabId: number, fn: (view: AppView) => AppView): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    t.amends.push(fn);
    this.deps.changed(tabId);
  }

  // ---- running commands

  private async describe(tabId: number, t: Tab): Promise<void> {
    const r = await this.deps.toFrame(tabId, 0, { kind: "describe" }).catch(() => null) as DescribeReply | null;
    if (r && typeof r === "object" && typeof r.url === "string") t.page = r;
    if (!this.deps.linking.job(tabId) && t.page) await this.deps.linking.match(tabId, t.page).catch(() => null);
  }

  private async dispatch(tabId: number, t: Tab, e: PolicyEvent, c: Chain): Promise<void> {
    if (c.stopped || !this.alive(tabId, t)) return;
    const l = this.deps.ledger;
    const cmds = decide(this.deps.behaviour(tabId), this.deps.paused(tabId), e, l.summary(tabId), (id) => {
      const x = l.get(tabId, id);
      return !!x && this.deps.skip(tabId, x);
    });
    for (const cmd of cmds) {
      if (c.stopped || !this.alive(tabId, t)) return;
      await this.exec(tabId, t, cmd, c);
    }
  }

  private async exec(tabId: number, t: Tab, cmd: Command, c: Chain): Promise<void> {
    switch (cmd.do) {
      case "notify":
        this.deps.log(tabId, cmd.what === "form" ? `A form with ${cmd.count} fields` : `${cmd.count} new fields`, c.why);
        this.deps.changed(tabId);
        return;
      case "scan": return this.scan(tabId, t, cmd.scope, cmd.probe, c);
      case "suggest": await this.suggest(tabId, t, cmd.ids, c); return;
      case "fill": return this.fill(tabId, t, cmd.ids, cmd.explicit, cmd.auto, c);
      case "attach_resume":
        this.deps.log(tabId, "Attaching the résumé", c.why);
        await this.deps.attachResume?.(tabId).catch(() => {});
        return;
      case "deliver_cover":
        this.deps.log(tabId, "Putting in the cover letter", c.why);
        await this.deps.deliverCover?.(tabId).catch(() => {});
        return;
    }
  }

  private begin(t: Tab, kind: Run["kind"], ids: string[], c: Chain, explicit = false, auto = false): Run {
    const run: Run = { id: this.nextRun(), kind, ids, done: 0, total: ids.length, frames: new Set(), chain: c, explicit, auto };
    t.run = run;
    return run;
  }

  /** The run is over (a paused fill stays, for Resume). */
  private end(t: Tab, run: Run): void {
    if (t.run === run && !run.paused) t.run = undefined;
  }

  private async scan(tabId: number, t: Tab, scope: "all" | "fresh", probe: boolean, c: Chain): Promise<void> {
    const l = this.deps.ledger;
    const formFrames = [...t.signals].filter(([, s]) => s.form).map(([f]) => f);
    let frames = c.user ? [...t.signals.keys()] : (c.frames ?? formFrames);
    if (!frames.length) frames = [0];
    const run = this.begin(t, "scan", [], c);
    run.total = frames.length;
    this.deps.log(tabId, scope === "fresh" ? "Scanning the new fields" : "Scanning the form", c.why);
    this.deps.changed(tabId);
    for (const frame of frames) {
      const r = await this.deps.toFrame(tabId, frame, { kind: "scan", scope, probe }).catch(() => null) as ScanReply | null;
      run.done++;
      if (c.stopped || !this.alive(tabId, t)) break;
      if (!r || typeof r !== "object" || !Array.isArray(r.fields)) continue;
      // the frame shows another document than the ledger holds for it (IDs restart in every document): its entries go
      if (l.frames(tabId)?.get(frame)?.doc !== undefined && l.frames(tabId)?.get(frame)?.doc !== r.doc) l.dropFrame(tabId, frame);
      const s = t.signals.get(frame);
      if (s && s.doc !== r.doc) t.signals.set(frame, { ...s, doc: r.doc });
      const top = frame === 0 ? t.page : undefined;
      const form: FrameForm = { doc: r.doc, frame, url: r.url, fields: r.fields, has_password: !!r.has_password,
        title: top?.title ?? "", headings: top?.headings ?? [], text: top?.text ?? "", jsonld: top?.jsonld ?? [],
        ...(r.autofill ? { autofill: true } : {}) };
      l.upsert(tabId, form, scope, this.skipper(tabId));
      this.deps.changed(tabId);
    }
    this.end(t, run);
    if (![...(l.frames(tabId)?.values() ?? [])].some((f) => f.has_password)) t.notAForm = false;
    this.deps.changed(tabId);
    if (c.stopped) return;
    const scanned = new Set(frames);
    const ids = l.all(tabId).filter((e) => scanned.has(e.frame) && e.status === "scanned" && !e.suggestion).map((e) => e.id);
    await this.dispatch(tabId, t, { kind: "scan_done", ids, origin: c.origin, user: c.user }, c);
  }

  /** These fields are `owner`'s now (Keep the site's, after a résumé parser): bulk and automatic fills leave them. */
  setOwner(tabId: number, ids: string[], owner: FieldEntry["owner"]): void {
    const l = this.deps.ledger;
    let any = false;
    for (const id of ids) if (l.get(tabId, id)) { l.patch(tabId, id, { owner }); any = true; }
    if (any) this.deps.changed(tabId);
  }

  /** The user said to always be asked about these fields: each not filled yet becomes a question now. */
  askAbout(tabId: number, ids: string[]): void {
    const l = this.deps.ledger;
    const items = ids.map((id) => l.get(tabId, id)).filter((e): e is FieldEntry => !!e && e.status !== "filled" && e.status !== "filling")
      .map((e): PlanItem => ({ id: e.id, action: "ask_user", question: e.field.label }));
    if (!items.length) return;
    l.setSuggestions(tabId, items);
    this.deps.changed(tabId);
  }

  /** The user's rules for a field the ledger meets for the first time (it starts unticked when they keep it untouched). */
  private skipper(tabId: number): (e: FieldEntry) => boolean {
    return (e) => this.deps.skip(tabId, e);
  }

  /** Reads these fields of one frame (tagged on the page, unknown to the ledger) and adds them to it. */
  private async scanIds(tabId: number, t: Tab, frame: number, ids: string[], c: Chain): Promise<void> {
    const l = this.deps.ledger;
    for (const id of ids) {
      const r = await this.deps.toFrame(tabId, frame, { kind: "scan", scope: { id }, probe: false }).catch(() => null) as ScanReply | null;
      if (c.stopped || !this.alive(tabId, t)) return;
      if (!r || typeof r !== "object" || !Array.isArray(r.fields) || !r.fields.length) continue;
      if (l.frames(tabId)?.get(frame)?.doc !== undefined && l.frames(tabId)?.get(frame)?.doc !== r.doc) l.dropFrame(tabId, frame);
      const top = frame === 0 ? t.page : undefined;
      l.upsert(tabId, { doc: r.doc, frame, url: r.url, fields: r.fields, has_password: !!r.has_password,
        title: top?.title ?? "", headings: top?.headings ?? [], text: top?.text ?? "", jsonld: top?.jsonld ?? [] }, "fresh", this.skipper(tabId));
    }
    this.deps.changed(tabId);
  }

  /** Suggestions for these fields from fill_plan, for the tab's job (started now when it has none). */
  private async suggest(tabId: number, t: Tab, ids: string[], c: Chain): Promise<void> {
    const l = this.deps.ledger;
    const want = ids.map((id) => l.get(tabId, id))
      .filter((e): e is FieldEntry => !!e && e.status !== "filled" && e.status !== "filling" && e.status !== "suggesting");
    if (!want.length) return;
    const password = (): boolean => [...(l.frames(tabId)?.values() ?? [])].some((f) => f.has_password) || !!t.page?.has_password;
    if (t.notAForm && password()) return;
    const run = this.begin(t, "suggest", want.map((e) => e.id), c);
    const asked = new Map(want.map((e) => [e.id, e.doc]));
    const ours = (id: string): FieldEntry | undefined => { const e = l.get(tabId, id); return e && e.doc === asked.get(id) ? e : undefined; };
    const back = (): void => {   // what got no suggestion goes back to what it was
      for (const id of asked.keys()) {
        const e = ours(id);
        if (e?.status !== "suggesting") continue;
        l.patch(tabId, id, { status: e.suggestion?.value !== undefined ? "suggested" : e.suggestion?.question !== undefined ? "question" : "scanned" });
      }
    };
    for (const e of want) l.patch(tabId, e.id, { status: "suggesting" });
    t.error = undefined;
    t.unlinked = false;
    this.deps.changed(tabId);
    this.deps.log(tabId, `Suggesting ${want.length} fields`, c.why);
    try {
      const b = this.deps.behaviour(tabId);
      const job = await this.deps.linking.start(tabId, t.page ?? NO_PAGE, c.user || b.scan === "auto");
      if (c.stopped || !this.alive(tabId, t)) return;
      if (!job) { t.unlinked = true; return; }
      l.useJob(tabId, job.job_id, this.skipper(tabId));   // another job's application keeps nothing of the last one's
      if (APPLIED_STATUSES.includes(job.status ?? "")) return;   // nothing left to fill (a page after the submit)
      const frames = l.frames(tabId);
      if (frames && this.deps.beforeSuggest) {
        const before = new Map(frames);
        await this.deps.beforeSuggest(tabId, job, frames, this.deps.paused(tabId));
        // a frame read again afterwards (the résumé's parser filled fields): its entries take what it shows now
        for (const [frame, f] of l.frames(tabId) ?? []) if (before.get(frame) !== f) l.upsert(tabId, f, "all", this.skipper(tabId));
        if (c.stopped || !this.alive(tabId, t)) return;
      }
      const mine = [...asked.keys()].map(ours).filter((e): e is FieldEntry => !!e);
      if (!mine.length) return;
      // a field the user always wants to be asked about is a question at once: Claude is not asked for it
      const asking = mine.filter((e) => this.deps.asks?.(tabId, e));
      l.setSuggestions(tabId, asking.map((e) => ({ id: e.id, action: "ask_user", question: e.field.label })));
      // the common boxes next, from the profile and exact saved answers (no Claude call): suggested at once
      const quick = await this.quick(job.job_id, mine.filter((e) => !asking.includes(e) && !isCoverField(e.field)));
      if (c.stopped || !this.alive(tabId, t) || this.deps.linking.job(tabId)?.job_id !== job.job_id) return;
      const instant = quick.filter((i) => ours(i.id)?.status === "suggesting");
      if (instant.length) {
        l.setSuggestions(tabId, instant);
        this.deps.changed(tabId);
      }
      const settled = new Set([...asking.map((e) => e.id), ...instant.map((i) => i.id)]);
      const now = mine.filter((e) => !settled.has(e.id));
      if (!now.length) {
        back();
        this.end(t, run);
        this.deps.changed(tabId);
        await this.dispatch(tabId, t, { kind: "suggest_done", ids: mine.map((e) => e.id), origin: c.origin, user: c.user }, c);
        return;
      }
      // only these fields are planned; the rest of the form goes along as context. A field the job's plan cache knows
      // by its sig is not asked of Claude again.
      const all = l.all(tabId);
      const r = (await this.deps.ask("fill_plan", { job_id: job.job_id, fields: all.map((e) => e.field),
        targets: now.map((e) => e.id), sigs: Object.fromEntries(all.map((e) => [e.id, e.sig])), has_password: password() })) as
        { items?: PlanItem[] };
      if (c.stopped || !this.alive(tabId, t) || this.deps.linking.job(tabId)?.job_id !== job.job_id) return;
      const cover = new Set(now.filter((e) => isCoverField(e.field)).map((e) => e.id));   // the cover letter has its own card
      const items = (Array.isArray(r?.items) ? r.items : []).filter((i) => typeof i?.id === "string" && ours(i.id))
        .map((i): PlanItem => cover.has(i.id) ? { id: i.id, action: "leave", reason: "the cover letter goes in from its card" } : i);
      // a field Claude took for another kind of question: that category's rule applies now (skipped: unticked;
      // always ask: a question)
      for (const id of l.setSuggestions(tabId, items)) {
        const e = l.get(tabId, id);
        if (!e) continue;
        if (this.deps.skip(tabId, e)) l.patch(tabId, id, { selected: false });
        else if (this.deps.asks?.(tabId, e) && e.status !== "filled") l.setSuggestions(tabId, [{ id, action: "ask_user", question: e.field.label }]);
      }
      back();
      this.end(t, run);
      this.deps.changed(tabId);
      await this.dispatch(tabId, t, { kind: "suggest_done", ids: mine.map((e) => e.id), origin: c.origin, user: c.user }, c);
    } catch (e) {
      if (c.stopped || !this.alive(tabId, t)) return;
      const err = toTabError(e);
      if (err.code === "not_application_form") t.notAForm = true;   // silently: a sign-in page, not an application
      else t.error = err;
    } finally {
      back();
      this.end(t, run);
      this.deps.changed(tabId);
    }
  }

  /** The helper's quick_values for these fields: a fill item for each one the profile or an exact saved answer settles,
   *  with no Claude call. None when it has none, or fails (an older helper): Claude is asked for them as before. */
  private async quick(jobId: number, want: FieldEntry[]): Promise<PlanItem[]> {
    if (!want.length) return [];
    const r = await this.deps.ask("quick_values", { job_id: jobId, fields: want.map((e) => e.field) }).catch(() => null) as
      { items?: PlanItem[] } | null;
    const ids = new Set(want.map((e) => e.id));
    return (Array.isArray(r?.items) ? r.items : [])
      .filter((i) => typeof i?.id === "string" && ids.has(i.id) && i.action === "fill" && i.value !== undefined);
  }

  private async fill(tabId: number, t: Tab, ids: string[], explicit: boolean, auto: boolean, c: Chain): Promise<void> {
    const l = this.deps.ledger;
    const entries = ids.map((id) => l.get(tabId, id))
      .filter((e): e is FieldEntry => !!e && e.suggestion?.value !== undefined && e.status !== "filling");
    if (!entries.length) return;
    const run = this.begin(t, "fill", entries.map((e) => e.id), c, explicit, auto);
    const byFrame = new Map<number, FieldEntry[]>();
    for (const e of entries) {
      if (!byFrame.has(e.frame)) byFrame.set(e.frame, []);
      byFrame.get(e.frame)!.push(e);
      l.patch(tabId, e.id, { status: "filling" });
    }
    const why = c.user ? c.why : "Auto mode";   // what set off each write
    this.deps.log(tabId, `Filling ${entries.length} field${entries.length === 1 ? "" : "s"}`, why);
    this.deps.changed(tabId);
    try {
      await Promise.all([...byFrame].map(async ([frame, list]) => {
        const doc = list[0].doc;
        const s = t.signals.get(frame);
        if (s && s.doc !== doc) return;   // the frame shows another document: these IDs mean other fields there
        const items = list.map((e): PlanItem => {
          const g = e.suggestion!;
          return { id: e.id, action: "fill", value: g.value, ...(g.source ? { source: g.source } : {}),
            ...(g.reason ? { reason: g.reason } : {}), ...(g.edited ? { edited: true } : {}), ...(c.replaceSite ? { replaceSite: true } : {}) };
        });
        run.frames.add(frame);
        const res = await this.deps.toFrame(tabId, frame, { kind: "fill", doc, items, run: run.id, explicit }).catch(() => null);
        if (!Array.isArray(res) || !this.alive(tabId, t)) return;
        const mine = (res as ItemResult[]).filter((r) => l.get(tabId, r.id)?.doc === doc);
        l.applyResults(tabId, run.id, mine, auto);
        for (const r of mine) if (r.state === "filled") this.deps.log(tabId, `Filled ${label(l.get(tabId, r.id))}`, why);
        run.done += mine.filter((r) => r.state !== "stopped").length;
        this.deps.changed(tabId);
      }));
    } finally {
      for (const e of entries) {
        const x = l.get(tabId, e.id);
        if (x?.status === "filling" && x.doc === e.doc) l.patch(tabId, e.id, { status: "suggested" });
      }
      this.end(t, run);
      this.deps.changed(tabId);
    }
  }

  // ---- the panel

  /** The user answered one of the tab's questions: saved to the answers bank, then filled into the field's frame at
   *  once — only while that frame still shows the document the question was asked in. */
  async answer(tabId: number, a: AnswerRequest): Promise<AnswerOutcome> {
    const t = this.tabs.get(tabId);
    const job = this.deps.linking.job(tabId);
    if (!t || !job) return { saved: false, filled: false, error: "this tab has no application" };
    if (t.answering.includes(a.field_id)) return { saved: false, filled: false, error: "already answering" };
    const l = this.deps.ledger;
    const e = l.get(tabId, a.field_id);
    const frame = e?.frame, doc = e?.doc;
    const done = (): void => { t.answering = t.answering.filter((id) => id !== a.field_id); };
    t.answering.push(a.field_id);
    this.deps.changed(tabId);
    try {
      await this.deps.ask("answer", { job_id: job.job_id, ...a });
    } catch (err) {
      const te = toTabError(err);
      const error = te.message.startsWith(`${te.code}: `) ? te.message.slice(te.code.length + 2) : te.message;
      done();
      if (te.code === "bad_request" && NEVER_SAVED.test(error)) {   // a password, an ID number, bank or card details
        t.notice = error.charAt(0).toUpperCase() + error.slice(1);
        const now = l.get(tabId, a.field_id);
        if (now && now.doc === doc && now.status === "question") l.patch(tabId, now.id, { status: "failed", error: "fill it in yourself; it is never saved" });
      } else {
        t.notice = `Couldn't save: ${error}`;
      }
      this.deps.changed(tabId);
      return { saved: false, filled: false, error };
    }
    done();
    const item: PlanItem = { id: a.field_id, action: "fill", value: a.answer, source: "answers" };
    const now = l.get(tabId, a.field_id);
    let result: ItemResult | undefined;
    if (now && frame !== undefined && now.frame === frame && now.doc === doc && (t.signals.get(frame)?.doc ?? doc) === doc) {
      l.setSuggestions(tabId, [item]);
      const run = this.nextRun();
      const r = await this.deps.toFrame(tabId, frame, { kind: "fill", doc: doc!, items: [item], run, explicit: true }).catch(() => null);
      result = Array.isArray(r) ? (r as ItemResult[])[0] : undefined;
      if (result && l.get(tabId, a.field_id)?.doc === doc) {
        l.applyResults(tabId, run, [result], false);
        if (result.state === "filled") this.deps.log(tabId, `Filled ${label(l.get(tabId, a.field_id))}`, "you answered its question");
      }
    }
    t.notice = result ? undefined : "Saved — the form changed, so it wasn't filled";
    this.deps.changed(tabId);
    return { saved: true, filled: result?.state === "filled" || result?.state === "same" };
  }

  /** Field fix for a frame of the tab, with the tab's job (none: no actions). */
  async fieldFix(tabId: number, req: FixRequest): Promise<FixAction[]> {
    const t = this.tabs.get(tabId);
    if (!t) return [];
    const job = this.deps.linking.job(tabId) ?? (t.page ? await this.deps.linking.start(tabId, t.page, false).catch(() => null) : null);
    if (!job) return [];
    const r = (await this.deps.ask("field_fix", { job_id: job.job_id, field: req.field, html: req.html, target: req.target,
      attempts: req.attempts })) as { actions?: FixAction[] };
    return Array.isArray(r?.actions) ? r.actions : [];
  }

  /** The form as the new panel shows it. */
  form(tabId: number): FormView | null {
    const t = this.tabs.get(tabId);
    if (!t) return null;
    const sigs = [...t.signals.values()].filter((s) => s.form);
    const out: FormView = { found: sigs.length > 0, fields: sigs.reduce((n, s) => n + s.fields, 0),
      fresh: sigs.reduce((n, s) => n + s.fresh, 0), ...this.deps.ledger.view(tabId) };
    const run = t.run;
    if (run) out.run = { id: run.id, kind: run.kind, done: run.done, total: run.total, ...(run.paused ? { paused: true } : {}) };
    const match = this.deps.linking.matched(tabId);
    if (match) out.match = match;
    return out;
  }

  /** Choose-fields mode is on for the tab. */
  choosing(tabId: number): boolean { return !!this.tabs.get(tabId)?.choosing; }

  /** The form part of the page's launcher (spec §6.2): what the tab's frames show and the ledger holds. */
  launcherState(tabId: number): Omit<LauncherState, "enabled" | "paused" | "posting"> | null {
    const f = this.form(tabId);
    if (!f) return null;
    const out: Omit<LauncherState, "enabled" | "paused" | "posting"> = { form: f.found, fields: f.fields, fresh: f.fresh,
      scanned: f.scanned, ready: f.entries.filter(fillable).length, needs: f.entries.filter(isNeeds).length,
      filled: f.entries.filter((e) => e.status === "filled" && e.owner !== "user").length };
    if (f.lastRun !== undefined) out.lastRun = f.lastRun;
    if (this.tabs.get(tabId)?.choosing) {
      out.choosing = true;
      out.selected = f.entries.filter((e) => tickable(e) && e.selected && !e.skipped).length;
    }
    if (f.run) out.run = f.run;
    return out;
  }

  /** The panel's application view (counts, what to check, questions), from the ledger. While no frame shows a form,
   *  a linked tab keeps its job's header and record. */
  app(tabId: number): AppView | null {
    const t = this.tabs.get(tabId);
    if (!t) return null;
    const l = this.deps.ledger;
    const job = this.deps.linking.job(tabId);
    const entries = l.all(tabId);
    const found = [...t.signals.values()].some((s) => s.form);
    let view: AppView = { status: "idle", amber: [], red: [], questions: [], ...(job ? { job } : {}) };
    if (!found) {   // no frame shows a form (a review step, the page after a submit): the job's header and record only
      if (!job) return null;
      view.formless = true;
    } else if (!(job && APPLIED_STATUSES.includes(job.status ?? "")) && !(t.notAForm && !t.error)) {
      let filled = 0, any = false;
      for (const e of entries) {
        if (e.suggestion || e.status === "filled" || e.status === "failed") any = true;
        if (e.owner === "user") continue;   // the user's field counts nowhere
        const at = { id: e.id, frame: e.frame, label: e.field.label || e.id };
        const g = e.suggestion;
        if (e.status === "question") {
          view.questions.push({ id: e.id, frame: e.frame, kind: e.field.kind, question: g?.question || at.label,
            ...(e.field.options?.length ? { options: e.field.options } : {}) });
        } else if (e.status === "filled") {
          if (STATED.has(g?.source)) filled++;
          else view.amber.push({ ...at, reason: g?.reason || (g?.source === "drafted" ? "drafted for this job" : "inferred") });
        } else if (e.status === "failed" && e.error !== "not found") {
          view.red.push({ ...at, why: e.error || "value did not stick" });
        }
      }
      if (any) view.counts = { filled, amber: view.amber.length, red: view.red.length + view.questions.length };
      const run = t.run;
      if (run && !run.paused) {
        view.status = run.kind === "fill" ? "filling" : "reading";
        if (run.kind === "fill") view.total = run.total;
      } else if (t.unlinked) view.status = "unlinked";
      else if (l.lastRun(tabId) !== undefined) view.status = "done";
      else view.status = "ready";
    }
    if (t.error) { view.status = "error"; view.error = t.error; }
    if (t.notice) view.notice = t.notice;
    if (t.answering.length) view.answering = [...t.answering];
    for (const fn of t.amends) view = fn(view);
    return view;
  }
}
