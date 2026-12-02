import type { CapturedField } from "../shared/types";

/*
 * What every step of a multi-step form held (spec §6.3 step 8, §6.7): Easy Apply, Workday and Indeed show one page of
 * fields at a time, and the page the user submits from may have none left. Each capture of a tab's job (a Next or
 * Continue click, and every submit) is kept per tab, the latest value of each field winning, and every `submitted`
 * call sends them all. Field IDs restart in every document: a field of an earlier document whose ID a later one
 * uses too goes out as "<id>@<doc>". Captures of another job start the tab's store again; record.ts drops it on a
 * relink, Change, another site, applied, or the tab closing.
 */

export interface Capture { doc: string; values: Record<string, unknown>; fields: Record<string, CapturedField> }
interface Entry { doc: string; id: string; value: unknown; field: CapturedField }

export class Steps {
  private tabs = new Map<number, { job: number; entries: Map<string, Entry> }>();

  /** Keeps what a capture of the tab's job `jobId` held (its latest value per field). */
  add(tabId: number, jobId: number, c: Capture): void {
    let t = this.tabs.get(tabId);
    if (!t || t.job !== jobId) this.tabs.set(tabId, (t = { job: jobId, entries: new Map() }));
    for (const [id, field] of Object.entries(c.fields ?? {})) {
      const key = `${c.doc}\n${id}`;
      t.entries.delete(key);   // to the end: the latest
      t.entries.set(key, { doc: c.doc, id, value: c.values?.[id], field });
    }
  }

  /** Everything kept for the tab's job with `caps` over it (they are the latest), in the order the form showed it. */
  merged(tabId: number, jobId: number, caps: Capture[]): { values: Record<string, unknown>; fields: Record<string, CapturedField> } {
    const t = this.tabs.get(tabId);
    const all = new Map(t?.job === jobId ? t.entries : []);
    for (const c of caps) {
      for (const [id, field] of Object.entries(c.fields ?? {})) {
        const key = `${c.doc}\n${id}`;
        all.delete(key);
        all.set(key, { doc: c.doc, id, value: c.values?.[id], field });
      }
    }
    const named: [string, Entry][] = [];
    const taken = new Set<string>();
    for (const e of [...all.values()].reverse()) {   // the latest keeps the bare ID
      const name = taken.has(e.id) ? `${e.id}@${e.doc}` : e.id;
      taken.add(e.id);
      named.push([name, e]);
    }
    named.reverse();
    return { values: Object.fromEntries(named.map(([n, e]) => [n, e.value])),
      fields: Object.fromEntries(named.map(([n, e]) => [n, e.field])) };
  }

  drop(tabId: number): void {
    this.tabs.delete(tabId);
  }
}
