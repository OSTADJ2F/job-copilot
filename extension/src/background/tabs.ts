import type { PostingRef, TabState } from "../shared/types";
import { siteOf } from "./site-identity";

/*
 * Per-tab state: the digest the panel shows (cleared when the tab's URL changes), and for linking an
 * application form to its posting:
 * - the last posting digested in each tab, kept across navigations (an Apply link often leads on in the same
 *   tab), but forgotten as soon as a digest of another page starts there (or the tab shows a posting it does not
 *   read), and set again only when that digest finds a posting; forgotten too when the top frame goes to another
 *   site, unless the user is following Apply from it (topCommitted). Each of those bumps the tab's posting epoch:
 *   a digest that comes back after its epoch moved on (it was still in flight) is not the tab's posting;
 * - the opener's posting at the moment a tab was opened from it (the digest then in flight, if any), never one
 *   the opener reads later; forgotten when the tab goes to another site by hand.
 * A posting older than POSTING_TTL_MS links nothing, so a form far later in the same tab (another site's /apply
 * page) is not filled for it.
 */
const POSTING_TTL_MS = 60 * 60 * 1000;
const FOLLOW_MS = 10 * 60 * 1000;
const postings = new Map<number, { ref: PostingRef; url: string; at: number }>();
const openers = new Map<number, { posting: Promise<PostingRef | null>; at: number }>();
const clicks = new Map<number, { url: string; at: number }>();   // tab -> its last Apply click, on the page at `url`
const tops = new Map<number, string>();                          // tab -> the site its top frame shows
const pages = new Map<number, string>();                         // tab -> the page of its posting (or one being read)
const epochs = new Map<number, number>();                        // tab -> bumped whenever its posting stops counting
const fresh = (at: number): boolean => Date.now() - at <= POSTING_TTL_MS;

/** The tab's posting epoch now: a digest started at another epoch is not the tab's posting. */
export const postingEpoch = (tabId: number): number => epochs.get(tabId) ?? 0;
const bump = (tabId: number): number => { epochs.set(tabId, postingEpoch(tabId) + 1); return postingEpoch(tabId); };

/** Navigations the user made by hand (typed, bookmarked, from the address bar, back or forward). */
const BY_HAND = new Set(["typed", "auto_bookmark", "generated", "keyword", "keyword_generated"]);
const byHand = (type: string | undefined, quals: string[]): boolean =>
  BY_HAND.has(type ?? "") || quals.includes("from_address_bar") || quals.includes("forward_back");
/** A navigation a click on Apply leads to: a link, a form submit, or a redirect. */
const leadsOn = (type: string | undefined, quals: string[]): boolean => !byHand(type, quals)
  && (type === "link" || type === "form_submit" || quals.includes("client_redirect") || quals.includes("server_redirect"));

/** The user clicked Apply on the tab's page at `url`. */
export function noteApplyClick(tabId: number, url: string): void {
  clicks.set(tabId, { url, at: Date.now() });
}

/** The tab's top frame committed `url`. On another site than the one it showed (or, the first time, than its posting's
 *  page): the tab's own posting, and a digest of it still in flight, are forgotten (the epoch moves on) unless the user
 *  is following Apply from it (an Apply click on that posting's page in the last 10 minutes, and a link, form submit or
 *  redirect); the opener's posting is forgotten when the user went there by hand. `forgot`: the tab's posting no longer
 *  counts (its application links again). */
export function topCommitted(tabId: number, url: string, type?: string, quals: string[] = []): { moved: boolean; forgot: boolean } {
  const site = siteOf(url), page = postings.get(tabId)?.url ?? pages.get(tabId);
  const was = tops.get(tabId) ?? (page ? siteOf(page) : undefined);
  if (site) tops.set(tabId, site);
  if (!site || was === undefined || site === was) return { moved: false, forgot: false };
  const click = clicks.get(tabId);
  const follows = leadsOn(type, quals) && !!page && click?.url === page && Date.now() - click.at <= FOLLOW_MS;
  if (byHand(type, quals)) openers.delete(tabId);
  if (follows) return { moved: true, forgot: false };
  postings.delete(tabId);
  pages.delete(tabId);
  bump(tabId);
  return { moved: true, forgot: true };
}

/** A digest of `url`, started at `epoch` (postingStarted), found this posting: it is the tab's posting unless the epoch
 *  moved on meanwhile. Without an epoch it is the tab's posting. Returns whether it was kept. */
export function rememberPosting(tabId: number, url: string, ref: PostingRef, epoch?: number): boolean {
  if (epoch !== undefined && epoch !== postingEpoch(tabId)) return false;
  postings.set(tabId, { ref, url, at: Date.now() });
  pages.set(tabId, url);
  return true;
}

/** A digest of `url` starts in the tab, or the tab shows a posting at `url` it does not read: a posting remembered from
 *  another page no longer counts, nor does a digest still in flight. Returns the new epoch (the new digest's). */
export function postingStarted(tabId: number, url: string): number {
  if (postings.get(tabId)?.url !== url) postings.delete(tabId);
  pages.set(tabId, url);
  return bump(tabId);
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
  clicks.delete(tabId);
  tops.delete(tabId);
  pages.delete(tabId);
  epochs.delete(tabId);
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

/** The tab's page is a posting the panel shows (not "No job posting found"). */
export const hasDigest = (tabId: number): boolean => {
  const result = states.get(tabId)?.result;
  return !!(result?.found && result.digest);
};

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
