import { isPosting } from "./detect";
import { norm } from "./labels";

/*
 * Waiting for the page to settle, and noticing the user's Apply click on a posting.
 */

export const QUIET_MS = 1500;
export const CAP_MS = 10000;
/** `start`: count from now, as if the tree had just changed (so a page that never changes settles too). `all`:
 *  attribute and text changes count too. */
export interface SettleOptions { quietMs?: number; capMs?: number; start?: boolean; all?: boolean }

/**
 * Calls `onSettle` once the element tree has stopped changing: no childList change for `quietMs`, or `capMs`
 * after the first change of a burst. Attribute changes never count (the snapshot writes data-jc-*) unless `all`,
 * nor changes made while `busy()` (a snapshot or a fill running), so the session can't feed itself; nor does a
 * settle that falls while busy. Returns stop.
 */
export function watchSettle(doc: Document, onSettle: () => void, busy: () => boolean,
  { quietMs = QUIET_MS, capMs = CAP_MS, start = false, all = false }: SettleOptions = {}): () => void {
  let first = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const fire = (): void => {
    timer = undefined;
    first = 0;
    if (!busy()) onSettle();   // a settle that falls in a snapshot or a fill is theirs (a fill looks again after)
  };
  const changed = (): void => {
    const now = Date.now();
    first ||= now;
    clearTimeout(timer);
    timer = setTimeout(fire, Math.max(0, Math.min(quietMs, first + capMs - now)));
  };
  const obs = new MutationObserver(() => { if (!busy()) changed(); });
  obs.observe(doc, { childList: true, subtree: true, ...(all ? { attributes: true, characterData: true } : {}) });
  if (start) changed();
  return () => { obs.disconnect(); clearTimeout(timer); };
}

/** Resolves once the page has settled (watchSettle), counting from now. */
export function settled(doc: Document, opts: SettleOptions = {}): Promise<void> {
  return new Promise((resolve) => {
    const stop = watchSettle(doc, () => { stop(); resolve(); }, () => false, { ...opts, start: true });
  });
}

const APPLY = /\bapply\b/i;
const CLICKABLE = "a, button, [role=button], input[type=submit], input[type=button]";
/** A toggle (a search filter pill, a tab, a checkbox): it says "Easy Apply" but applies to nothing. */
const TOGGLE = "[aria-pressed], [aria-checked], [role=switch], [role=checkbox], [role=radio], [role=tab], "
  + "[role=menuitemcheckbox], [role=menuitemradio], [role=option]";
/** The site's own chrome: search, toolbars, navigation, and the page's banner (a header outside the content). */
const CHROME = "[role=search], [role=toolbar], [role=navigation], [role=banner], nav";
const CONTENT = "main, article, section, aside, [role=main], [role=dialog], [role=article]";

function inChrome(el: Element): boolean {
  if (el.closest(CHROME)) return true;
  for (let h = el.closest("header"); h; h = h.parentElement?.closest("header") ?? null) {
    if (!h.parentElement?.closest(CONTENT)) return true;   // the page's banner, not a posting's own header
  }
  return false;
}

/** On a job posting, reports the user's click on a link or button reading "apply" (capture phase), never a toggle
 *  or a control in the site's search, toolbars, navigation or banner. The click itself goes on untouched: nothing is
 *  prevented or changed. Returns stop. */
export function watchApplyClicks(doc: Document, report: () => void): () => void {
  const onClick = (e: Event): void => {
    if (!e.isTrusted || !(e.target instanceof Element)) return;
    const hit = e.target.closest<HTMLElement>(CLICKABLE);
    if (!hit || hit.closest(TOGGLE) || inChrome(hit)) return;
    const words = norm(hit.innerText || (hit as HTMLInputElement).value || hit.getAttribute("aria-label"));
    if (words.length <= 60 && APPLY.test(words) && isPosting(doc, doc.location.href)) report();
  };
  doc.addEventListener("click", onClick, true);
  return () => doc.removeEventListener("click", onClick, true);
}
