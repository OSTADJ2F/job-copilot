import { CATEGORIES, type Category } from "../shared/settings";
import { categoryOf, withSigs } from "../shared/sig";
import type { EntryStatus, EntryView, Field, FieldEntry, FormView, FrameForm, ItemResult, Owner, PlanItem } from "../shared/types";
import { isCoverField } from "./cover-fields";
import { resumeFieldOf } from "./resume-fields";
import type { StorageArea } from "./settings";

/*
 * The field ledger (spec §5.2): one entry per field of a tab, the worker's source of truth for what was scanned,
 * suggested, filled, skipped or taken by the user. A field that comes back with a new ID but the same signature (a
 * re-render) keeps what the ledger knew of it. The user's choices (skipped, unticked, owned) and "already filled by
 * itself" are also kept per tab in a FlagStore (chrome.storage.session), so a restarted worker or a reloaded page
 * still has them; suggestions and values are not.
 */

export interface Flags { [sig: string]: { skipped?: true; selected?: false; owner?: "user"; autoFilled?: true } }
export interface FlagStore { load(tabId: number): Promise<Flags | undefined>; save(tabId: number, flags: Flags): void }
export interface SummaryEntry {
  id: string; frame: number; status: EntryStatus; owner: Owner; empty: boolean; skipped: boolean; selected: boolean;
  autoFilled: boolean; hasValue: boolean; category: Category;
}
export interface LedgerSummary { scanned: boolean; entries: SummaryEntry[]; resumeField: boolean; coverField: boolean }

/** Flags kept in a storage area under "flags:<tabId>". */
export function areaFlagStore(area: StorageArea): FlagStore {
  return {
    load: async (tabId) => (await area.get(`flags:${tabId}`)) as Flags | undefined,
    save: (tabId, flags) => { void area.set(`flags:${tabId}`, flags).catch(() => {}); },
  };
}

interface Tab {
  entries: Map<string, FieldEntry>;
  frames: Map<number, FrameForm>;
  flags: Flags;
  runs: Map<number, string[]>;
  lastRun?: number;
  scanned: boolean;
  /** The job the flags were made for (once a suggest linked one): another job's application starts with none. */
  flagsJob?: number;
  /** Entries whose skipped / unticked / owned / auto-filled state came from the flags, not from this page. */
  fromFlags: Set<string>;
  /** Entries no longer on the page in a document still shown (setAside): the next scan of their frame takes back
   *  what they knew, by signature. */
  aside: Map<number, FieldEntry[]>;
}

export const isEmpty = (v: Field["value"]): boolean =>
  v === null || v === undefined || v === "" || v === false || (Array.isArray(v) && v.length === 0);

const CARRIED = ["suggestion", "selected", "skipped", "owner", "autoFilled", "written", "leftWhy"] as const;

export class Ledger {
  private tabs = new Map<number, Tab>();

  constructor(private readonly store?: FlagStore) {}

  private tab(tabId: number): Tab {
    let t = this.tabs.get(tabId);
    if (!t) {
      t = { entries: new Map(), frames: new Map(), flags: {}, runs: new Map(), scanned: false, fromFlags: new Set(), aside: new Map() };
      this.tabs.set(tabId, t);
    }
    return t;
  }

  /** Loads the tab's flags (after a worker restart). */
  async restore(tabId: number): Promise<void> {
    const flags = await this.store?.load(tabId).catch(() => undefined);
    if (!flags) return;
    const t = this.tab(tabId);
    t.flags = { ...flags, ...t.flags };
    for (const e of t.entries.values()) if (this.applyFlags(e, t.flags[e.sig])) t.fromFlags.add(e.id);
  }

  private applyFlags(e: FieldEntry, f: Flags[string] | undefined): boolean {
    if (!f) return false;
    if (f.skipped) e.skipped = true;
    if (f.selected === false) e.selected = false;
    if (f.owner === "user") e.owner = "user";
    if (f.autoFilled) e.autoFilled = true;
    return true;
  }

  /** The tab's application is for this job now. The flags belong to one application (its re-renders and reloads):
   *  when the job is another one, they go, and so does what they set on the entries of the form shown now. */
  useJob(tabId: number, jobId: number, skip?: (e: FieldEntry) => boolean): void {
    const t = this.tab(tabId);
    if (t.flagsJob === jobId) return;
    const first = t.flagsJob === undefined;
    t.flagsJob = jobId;
    if (first) return;   // the flags so far were made before any job was known: this one's
    t.flags = {};
    this.store?.save(tabId, {});
    for (const id of t.fromFlags) {
      const e = t.entries.get(id);
      if (!e) continue;
      Object.assign(e, { skipped: false, selected: !skip?.(e), autoFilled: false });
      if (e.owner === "user") e.owner = "none";
    }
    t.fromFlags.clear();
  }

  private saveFlag(tabId: number, e: FieldEntry): void {
    const t = this.tab(tabId);
    const f: Flags[string] = {};
    if (e.skipped) f.skipped = true;
    if (!e.selected) f.selected = false;
    if (e.owner === "user") f.owner = "user";
    if (e.autoFilled) f.autoFilled = true;
    const before = JSON.stringify(t.flags[e.sig] ?? {});
    if (Object.keys(f).length) t.flags[e.sig] = f; else delete t.flags[e.sig];
    if (JSON.stringify(f) !== before) this.store?.save(tabId, t.flags);
  }

  /** A frame's scan. "all" replaces the frame's entries; "fresh" adds. Entries whose sig was known keep suggestion,
   *  selected, skipped, owner, autoFilled, written. Returns the ids that are new to the ledger. */
  upsert(tabId: number, form: FrameForm, scope: "all" | "fresh", skip?: (e: FieldEntry) => boolean): string[] {
    const t = this.tab(tabId);
    t.scanned = true;
    const old = [...t.entries.values()].filter((e) => e.frame === form.frame);
    old.push(...(t.aside.get(form.frame) ?? []).filter((a) => !old.some((e) => e.sig === a.sig)));
    t.aside.delete(form.frame);
    const prev = t.frames.get(form.frame);
    let fields = form.fields;
    if (scope === "fresh" && prev) {
      const incoming = new Map(form.fields.map((f) => [f.id, f]));
      fields = [...prev.fields.map((f) => incoming.get(f.id) ?? f), ...form.fields.filter((f) => !prev.fields.some((p) => p.id === f.id))];
    }
    t.frames.set(form.frame, { ...form, fields });
    const bySig = new Map(old.map((e) => [e.sig, e]));
    const fresh: string[] = [];
    const next = new Map<string, FieldEntry>();
    for (const [id, e] of t.entries) if (e.frame !== form.frame) next.set(id, e);   // other frames stay as they were
    const frameEntries: FieldEntry[] = [];
    for (const { field, sig } of withSigs(fields)) {
      const known = old.find((e) => e.id === field.id) ?? bySig.get(sig);
      const e: FieldEntry = {
        id: field.id, frame: form.frame, doc: form.doc, field, sig, category: categoryOf(field), status: "scanned",
        selected: true, skipped: false, owner: "none", autoFilled: false,
      };
      if (known) {
        for (const k of CARRIED) if (known[k] !== undefined) (e as unknown as Record<string, unknown>)[k] = known[k];
        e.status = known.status === "suggesting" || known.status === "filling" ? (known.suggestion ? "suggested" : "scanned") : known.status;
        if (known.error) e.error = known.error;
      } else {
        if (skip?.(e)) e.selected = false;   // a field the user's rules keep untouched starts unticked
        if (this.applyFlags(e, t.flags[sig])) t.fromFlags.add(field.id);
      }
      if (!known) fresh.push(field.id);   // a re-rendered field (new ID, known sig) is not new to the ledger
      frameEntries.push(e);
    }
    // the frame's entries in document order; frames by number
    for (const e of frameEntries) next.set(e.id, e);
    t.entries = new Map([...next.values()].sort((a, b) => a.frame - b.frame).map((e) => [e.id, e]));
    return fresh;
  }

  /** The frame's document shows none of its listed fields any more (its next step, or the form drawn again): they
   *  leave the list, and the frame's next scan takes back what they knew by signature. */
  setAside(tabId: number, frame: number): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    const gone = [...t.entries.values()].filter((e) => e.frame === frame);
    this.dropFrame(tabId, frame);
    t.aside.set(frame, gone);
  }

  /** Navigation: the frame's entries go (all frames when none is named); the flags stay. */
  dropFrame(tabId: number, frame?: number): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    if (frame === undefined) t.aside.clear(); else t.aside.delete(frame);
    for (const [id, e] of t.entries) if (frame === undefined || e.frame === frame) t.entries.delete(id);
    if (frame === undefined) t.frames.clear(); else t.frames.delete(frame);
    if (!t.entries.size) t.scanned = false;
  }

  /** The tab closed. */
  remove(tabId: number): void {
    if (this.tabs.delete(tabId)) this.store?.save(tabId, {});
  }

  frames(tabId: number): Map<number, FrameForm> | undefined {
    const t = this.tabs.get(tabId);
    return t && t.frames.size ? t.frames : undefined;
  }

  get(tabId: number, id: string): FieldEntry | undefined { return this.tabs.get(tabId)?.entries.get(id); }

  /** Top frame first, document order. */
  all(tabId: number): FieldEntry[] { return [...(this.tabs.get(tabId)?.entries.values() ?? [])]; }

  /** fill -> suggested; ask_user -> question; leave -> left (with why). */
  /** Returns the ids whose category changed: Claude took the field for another kind of question than its label said. */
  setSuggestions(tabId: number, items: PlanItem[]): string[] {
    const moved: string[] = [];
    for (const it of items) {
      const e = this.get(tabId, it.id);
      if (!e) continue;
      const cat = it.category as Category | undefined;
      if (cat && cat !== "other" && cat !== e.category && CATEGORIES.includes(cat)) { e.category = cat; moved.push(e.id); }
      if (it.action === "fill") {
        const s: FieldEntry["suggestion"] = { value: it.value };
        if (it.source) s.source = it.source;
        if (it.reason) s.reason = it.reason;
        if (it.edited) s.edited = true;
        e.suggestion = s;
        if (e.status !== "filled") e.status = "suggested";
        delete e.leftWhy;
      } else if (it.action === "ask_user") {
        e.suggestion = { question: it.question ?? e.field.label };
        if (e.status !== "filled") e.status = "question";
      } else {
        e.status = "left";
        e.leftWhy = it.reason ?? "";
        delete e.suggestion;
      }
      delete e.error;
    }
    return moved;
  }

  patch(tabId: number, id: string, p: Partial<Pick<FieldEntry, "status" | "selected" | "skipped" | "owner" | "error" | "suggestion">>): void {
    const e = this.get(tabId, id);
    if (!e) return;
    Object.assign(e, p);
    if ("error" in p && p.error === undefined) delete e.error;
    if ("suggestion" in p && p.suggestion === undefined) delete e.suggestion;
    this.saveFlag(tabId, e);
  }

  /** What a frame did with a fill. */
  applyResults(tabId: number, run: number, results: ItemResult[], auto: boolean): void {
    const t = this.tab(tabId);
    const filled: string[] = [];
    for (const r of results) {
      const e = t.entries.get(r.id);
      if (!e) continue;
      switch (r.state) {
        case "filled":
        case "same":
          e.status = "filled";
          e.owner = "extension";
          if (auto) e.autoFilled = true;
          e.written = { value: e.suggestion?.value ?? "", before: r.before ?? null, at: Date.now(), run };
          delete e.error;
          filled.push(e.id);
          break;
        case "user": e.owner = "user"; break;
        case "site": e.owner = "site"; break;
        case "failed": e.status = "failed"; e.error = r.error ?? "didn't stick"; break;
        case "ask": e.status = "question"; break;
        case "left": e.status = "left"; if (r.error) e.leftWhy = r.error; break;
        case "stopped": break;
      }
      this.saveFlag(tabId, e);
    }
    if (filled.length) {
      t.runs.set(run, [...(t.runs.get(run) ?? []), ...filled]);
      t.lastRun = run;
    }
  }

  /** Undone: back to the suggestion, nobody's. */
  undone(tabId: number, ids: string[]): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    for (const id of ids) {
      const e = t.entries.get(id);
      if (!e) continue;
      e.status = e.suggestion?.value !== undefined ? "suggested" : "scanned";
      e.owner = "none";
      delete e.written;
      delete e.error;
      this.saveFlag(tabId, e);
    }
    for (const [run, list] of t.runs) {
      const rest = list.filter((id) => !ids.includes(id));
      if (rest.length) t.runs.set(run, rest); else t.runs.delete(run);
    }
    if (t.lastRun !== undefined && !t.runs.has(t.lastRun)) t.lastRun = t.runs.size ? Math.max(...t.runs.keys()) : undefined;
  }

  lastRun(tabId: number): number | undefined { return this.tabs.get(tabId)?.lastRun; }

  idsOfRun(tabId: number, run: number): string[] { return [...(this.tabs.get(tabId)?.runs.get(run) ?? [])]; }

  summary(tabId: number): LedgerSummary {
    const t = this.tabs.get(tabId);
    const all = this.all(tabId);
    const fields = all.map((e) => e.field);
    return {
      scanned: !!t?.scanned,
      entries: all.map((e) => ({
        id: e.id, frame: e.frame, status: e.status, owner: e.owner, empty: isEmpty(e.field.value), skipped: e.skipped,
        selected: e.selected, autoFilled: e.autoFilled, hasValue: e.suggestion?.value !== undefined, category: e.category,
      })),
      resumeField: !!resumeFieldOf(fields),
      coverField: fields.some(isCoverField),
    };
  }

  view(tabId: number): Pick<FormView, "scanned" | "entries" | "lastRun"> {
    const t = this.tabs.get(tabId);
    const out: Pick<FormView, "scanned" | "entries" | "lastRun"> = { scanned: !!t?.scanned, entries: this.all(tabId).map(entryView) };
    if (t?.lastRun !== undefined) out.lastRun = t.lastRun;
    return out;
  }
}

export function entryView(e: FieldEntry): EntryView {
  const v: EntryView = {
    id: e.id, frame: e.frame, sig: e.sig, label: e.field.label, kind: e.field.kind, required: e.field.required,
    category: e.category, status: e.status, selected: e.selected, skipped: e.skipped, owner: e.owner,
  };
  if (e.field.section) v.section = e.field.section;
  if (e.field.options) v.options = e.field.options;
  const s = e.suggestion;
  const value = e.status === "filled" ? e.written?.value ?? s?.value : s?.value;
  if (value !== undefined) v.value = value;
  if (s?.source) v.source = s.source;
  if (s?.reason) v.reason = s.reason;
  if (s?.question) v.question = s.question;
  if (s?.edited) v.edited = true;
  if (e.error) v.error = e.error;
  if (e.leftWhy !== undefined) v.leftWhy = e.leftWhy;
  return v;
}
