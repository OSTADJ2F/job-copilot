import type { PostingRef, TabState } from "../shared/types";

/*
 * Per-tab state: the digest the panel shows (cleared when the tab's URL changes), and for linking an
 * application form to its posting:
 * - the last posting digested in each tab, kept across navigations (an Apply link often leads on in the same
 *   tab), but forgotten as soon as a digest of another page starts there, and set again only when that
 *   digest finds a posting;
 * - the opener's posting at the moment a tab was opened from it (the digest then in flight, if any), never one
 *   the opener reads later.
 * A posting older than POSTING_TTL_MS links nothing, so a form far later in the same tab (another site's /apply
 * page) is not filled for it.
 */
const POSTING_TTL_MS = 60 * 60 * 1000;
const postings = new Map<number, { ref: PostingRef; url: string; at: number }>();
const openers = new Map<number, { posting: Promise<PostingRef | null>; at: number }>();
const fresh = (at: number): boolean => Date.now() - at <= POSTING_TTL_MS;

/** A digest of `url` found this posting in the tab. */
export function rememberPosting(tabId: number, url: string, ref: PostingRef): void {
  postings.set(tabId, { ref, url, at: Date.now() });
}

/** A digest of `url` starts in the tab: a posting remembered from another page no longer counts. */
export function postingStarted(tabId: number, url: string): void {
  if (postings.get(tabId)?.url !== url) postings.delete(tabId);
}

export function postingOf(tabId: number): PostingRef | null {
  const seen = postings.get(tabId);
  return seen && fresh(seen.at) ? seen.ref : null;
}

/** A tab was opened from another: `posting` is what the opener showed then (its digest in flight, or its
 *  posting). */
export function noteOpener(tabId: number, posting: Promise<PostingRef | null>): void {
  openers.set(tabId, { posting, at: Date.now() });
}

export async function openerPostingOf(tabId: number): Promise<PostingRef | null> {
  const seen = openers.get(tabId);
  return seen && fresh(seen.at) ? await seen.posting : null;
}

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
