import type { ActivityLine } from "../shared/types";

/** The newest this many lines are kept per tab. */
export const ACTIVITY_CAP = 100;

/** What the extension did on each tab and why (spec §6.2's activity card), newest first; kept until the tab closes. */
export class Activity {
  private tabs = new Map<number, ActivityLine[]>();

  add(tabId: number, text: string, why: string, at: number = Date.now()): void {
    const lines = this.tabs.get(tabId) ?? [];
    lines.unshift({ text, why, at });
    if (lines.length > ACTIVITY_CAP) lines.length = ACTIVITY_CAP;
    this.tabs.set(tabId, lines);
  }

  list(tabId: number): ActivityLine[] { return [...(this.tabs.get(tabId) ?? [])]; }

  remove(tabId: number): void { this.tabs.delete(tabId); }
}
