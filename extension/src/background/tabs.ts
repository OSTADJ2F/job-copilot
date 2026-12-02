import type { TabState } from "../shared/types";

/** Per-tab digest state, keyed by tab id. Lives only as long as the service worker. */
const states = new Map<number, TabState>();

export const getState = (tabId: number): TabState | null => states.get(tabId) ?? null;

export function setState(tabId: number, state: TabState): void {
  states.set(tabId, state);
}

/** Updates a tab's state, but only while it still shows `url` (the tab may have moved on). */
export function patchState(tabId: number, url: string, patch: Partial<TabState>): TabState | null {
  const cur = states.get(tabId);
  if (!cur || cur.url !== url) return null;
  const next = { ...cur, ...patch };
  states.set(tabId, next);
  return next;
}

export function clearState(tabId: number): void {
  states.delete(tabId);
}

export const hasDigest = (tabId: number): boolean => !!states.get(tabId)?.result?.digest;
