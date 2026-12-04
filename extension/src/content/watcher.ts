import type { SignalMessage } from "../shared/types";
import { isApplicationForm, onBoard } from "./detect";
import { freshCount } from "./snapshot";

/*
 * Notices a form without touching it (spec §5.6): after the page has been quiet for a moment, a count of its
 * visible fields, how many no scan has tagged yet, and how many tagged ones are still there. Nothing is read,
 * tagged, opened or sent to Claude here; the background decides what follows.
 */

export const WATCH_QUIET_MS = 800;

type Signal = Omit<SignalMessage, "kind" | "doc">;

/** Reports once after the first quiet period (when the page shows a form) and again whenever form, fields, fresh or
 *  kept change. Changes under a node `ignore` accepts (the extension's own overlay) do not count. Returns stop, with
 *  `again()`: report now, changed or not (a restarted worker asks). */
export function watchForm(doc: Document, report: (s: Signal) => void,
  { quietMs = WATCH_QUIET_MS, ignore }: { quietMs?: number; ignore?: (n: Node) => boolean } = {}): (() => void) & { again(): void } {
  let last = "";
  let held = false;   // this document has shown a form
  let timer: ReturnType<typeof setTimeout> | undefined;
  const check = (): void => {
    timer = undefined;
    const url = doc.location.href;
    const counts = freshCount(doc);
    const form = isApplicationForm(doc, url) || (held && !onBoard(url) && counts.fields > 0);
    if (!form && !held) return;   // nothing to say about a page that never showed a form
    held ||= form;
    const s: Signal = { url, form, ...(form ? counts : { fields: 0, fresh: 0, kept: 0 }) };
    const key = JSON.stringify([s.form, s.fields, s.fresh, s.kept]);
    if (key === last) return;
    last = key;
    report(s);
  };
  const later = (): void => { clearTimeout(timer); timer = setTimeout(check, quietMs); };
  const obs = new MutationObserver((records) => {
    // the overlay's own changes: inside its shadow root, or the host itself going in or out
    const own = (r: MutationRecord): boolean => ignore!(r.target)
      || (r.addedNodes.length + r.removedNodes.length > 0 && [...r.addedNodes, ...r.removedNodes].every((n) => ignore!(n)));
    if (ignore && records.every(own)) return;
    later();
  });
  obs.observe(doc, { childList: true, subtree: true });
  later();
  let stopped = false;
  return Object.assign(() => { stopped = true; obs.disconnect(); clearTimeout(timer); },
    { again: (): void => { if (stopped) return; clearTimeout(timer); last = ""; check(); } });
}
