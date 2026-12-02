import type { PostingRef, TabState } from "../shared/types";

/*
 * Per-tab state: the digest the panel shows (cleared when the tab's URL changes), and for linking an
 * application form to its posting, the last posting digested in each tab (kept across navigations, since an
 * Apply link often leads on in the same tab) and the opener's posting at the moment a tab was opened from it
 * (the opener may move on to another posting before the form loads). A posting older than POSTING_TTL_MS
 * links nothing, so a form far later in the same tab (another site's /apply page) is not filled for it.
 */
const POSTING_TTL_MS = 60 * 60 * 1000;
interface Seen { ref: PostingRef; at: number }
const postings = new Map<number, Seen>();
const openers = new Map<number, Seen>();
const fresh = (s: Seen | undefined): PostingRef | null => (s && Date.now() - s.at <= POSTING_TTL_MS ? s.ref : null);

export function rememberPosting(tabId: number, ref: PostingRef): void {
  postings.set(tabId, { ref, at: Date.now() });
}

export const postingOf = (tabId: number): PostingRef | null => fresh(postings.get(tabId));

/** A tab was opened from `openerTabId`: it keeps the posting the opener showed then. */
export function noteOpener(tabId: number, openerTabId: number): void {
  const seen = postings.get(openerTabId);
  if (seen) openers.set(tabId, seen);
}

export const openerPostingOf = (tabId: number): PostingRef | null => fresh(openers.get(tabId));

export function forgetTab(tabId: number): void {
  postings.delete(tabId);
  openers.delete(tabId);
}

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

export const tabIdsWithState = (): number[] => [...states.keys()];

/** The tab whose digest has this key, so Save acts on exactly what the panel showed. */
export function findByKey(key: string): [number, TabState] | null {
  for (const [id, s] of states) if (s.result?.key === key) return [id, s];
  return null;
}

/** Cheap identity for a digest request: url, text length and a 32-bit hash of the text. */
export function requestKey(url: string, text: string): string {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (Math.imul(h, 31) + text.charCodeAt(i)) | 0;
  return `${url}|${text.length}|${h}`;
}

/** True while an identical request is already in flight, so it need not be sent again. */
export function isInFlight(state: TabState | null, key: string): boolean {
  return !!state && state.status === "reading" && state.reqKey === key;
}
