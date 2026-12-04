/** What the page shows of the tab's state: the launcher of the top frame (spec §6.2) and the badges (spec §6.1): after every change of a tab's ledger, each frame gets the badge states of its
 *  document's fields — only when they changed, and at most once per turn of the event loop. A frame whose entries are
 *  gone gets an empty list, so its badges go too. */
import { badgeStateOf } from "../shared/badges";
import type { DocKind, EntryView, FrameCommand, LauncherState } from "../shared/types";

export interface MarksDeps {
  entries(tabId: number): EntryView[];
  /** The document each frame of the tab shows, as the ledger holds it. */
  docs(tabId: number): Map<number, string>;
  /** The documents a file field's badge can attach now. */
  ready(tabId: number): DocKind[];
  send(tabId: number, frame: number, cmd: FrameCommand): Promise<unknown>;
  /** Choose-fields mode: the badges carry ticks. */
  choosing?(tabId: number): boolean;
  /** What the top frame's launcher shows (null: nothing to show). */
  launcher?(tabId: number): LauncherState | null;
}

export class Marks {
  private last = new Map<number, Map<number, { doc: string; key: string }>>();
  private lastLauncher = new Map<number, string>();
  private queued = new Set<number>();
  constructor(private deps: MarksDeps) {}

  /** Sends the tab's badges soon (several changes in one turn send once). */
  sync(tabId: number): void {
    if (this.queued.has(tabId)) return;
    this.queued.add(tabId);
    setTimeout(() => { this.queued.delete(tabId); this.now(tabId); }, 0);
  }

  now(tabId: number): void {
    if (this.deps.launcher) {
      const state = this.deps.launcher(tabId);
      const key = JSON.stringify(state);
      if (key !== (this.lastLauncher.get(tabId) ?? "null")) {
        this.lastLauncher.set(tabId, key);
        void this.deps.send(tabId, 0, { kind: "launcher", state }).catch(() => {});
      }
    }
    const docs = this.deps.docs(tabId);
    const byFrame = new Map<number, EntryView[]>();
    for (const e of this.deps.entries(tabId)) byFrame.set(e.frame, [...(byFrame.get(e.frame) ?? []), e]);
    const sent = this.last.get(tabId) ?? new Map<number, { doc: string; key: string }>();
    this.last.set(tabId, sent);
    const ready = this.deps.ready(tabId);
    const choosing = !!this.deps.choosing?.(tabId);
    const frames = new Set([...byFrame.keys(), ...sent.keys()]);
    for (const frame of frames) {
      const doc = docs.get(frame) ?? sent.get(frame)?.doc;
      if (doc === undefined) continue;
      const entries = (byFrame.get(frame) ?? []).map(badgeStateOf);
      const key = JSON.stringify([doc, entries, ready, choosing]);
      if (sent.get(frame)?.key === key) continue;
      if (entries.length) sent.set(frame, { doc, key }); else sent.delete(frame);
      void this.deps.send(tabId, frame, { kind: "marks", doc, entries, docs: ready, ...(choosing ? { choosing } : {}) }).catch(() => {});
    }
  }

  remove(tabId: number): void { this.last.delete(tabId); this.lastLauncher.delete(tabId); this.queued.delete(tabId); }
}
