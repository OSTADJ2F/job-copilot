/** The badges on the page (spec §6.1): after every change of a tab's ledger, each frame gets the badge states of its
 *  document's fields — only when they changed, and at most once per turn of the event loop. A frame whose entries are
 *  gone gets an empty list, so its badges go too. */
import { badgeStateOf } from "../shared/badges";
import type { DocKind, EntryView, FrameCommand } from "../shared/types";

export interface MarksDeps {
  entries(tabId: number): EntryView[];
  /** The document each frame of the tab shows, as the ledger holds it. */
  docs(tabId: number): Map<number, string>;
  /** The documents a file field's badge can attach now. */
  ready(tabId: number): DocKind[];
  send(tabId: number, frame: number, cmd: FrameCommand): Promise<unknown>;
}

export class Marks {
  private last = new Map<number, Map<number, { doc: string; key: string }>>();
  private queued = new Set<number>();
  constructor(private deps: MarksDeps) {}

  /** Sends the tab's badges soon (several changes in one turn send once). */
  sync(tabId: number): void {
    if (this.queued.has(tabId)) return;
    this.queued.add(tabId);
    setTimeout(() => { this.queued.delete(tabId); this.now(tabId); }, 0);
  }

  now(tabId: number): void {
    const docs = this.deps.docs(tabId);
    const byFrame = new Map<number, EntryView[]>();
    for (const e of this.deps.entries(tabId)) byFrame.set(e.frame, [...(byFrame.get(e.frame) ?? []), e]);
    const sent = this.last.get(tabId) ?? new Map<number, { doc: string; key: string }>();
    this.last.set(tabId, sent);
    const ready = this.deps.ready(tabId);
    const frames = new Set([...byFrame.keys(), ...sent.keys()]);
    for (const frame of frames) {
      const doc = docs.get(frame) ?? sent.get(frame)?.doc;
      if (doc === undefined) continue;
      const entries = (byFrame.get(frame) ?? []).map(badgeStateOf);
      const key = JSON.stringify([doc, entries, ready]);
      if (sent.get(frame)?.key === key) continue;
      if (entries.length) sent.set(frame, { doc, key }); else sent.delete(frame);
      void this.deps.send(tabId, frame, { kind: "marks", doc, entries, docs: ready }).catch(() => {});
    }
  }

  remove(tabId: number): void { this.last.delete(tabId); this.queued.delete(tabId); }
}
