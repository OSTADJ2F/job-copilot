import { APPLY_PATTERNS, BOARD_APPLY_PATTERNS, BOARD_HOSTS, POSTING_PATTERNS, POSTING_SHOWN, WORKDAY_AUTOFILL } from "./sites";
import { jsonLd } from "./pagetext";
import { formSignals, hasPassword, shown } from "./snapshot";

function hasJobPostingType(node: unknown): boolean {
  if (Array.isArray(node)) return node.some(hasJobPostingType);
  if (!node || typeof node !== "object") return false;
  const o = node as Record<string, unknown>;
  const t = o["@type"];
  if (t === "JobPosting" || (Array.isArray(t) && t.includes("JobPosting"))) return true;
  return hasJobPostingType(o["@graph"]);
}

export function isPosting(doc: Document, url: string): boolean {
  if (POSTING_PATTERNS.some((p) => p.test(url))) return true;
  return jsonLd(doc).some(hasJobPostingType);
}

/** The page shows its posting: the site's marker is there (POSTING_SHOWN), or the site has none. */
export function postingShown(doc: Document, url: string): boolean {
  let host: string;
  try {
    host = new URL(url).hostname;
  } catch {
    return true;
  }
  const site = POSTING_SHOWN.find((s) => s.host.test(host));
  return !site || !!doc.querySelector(site.selector);
}

/** A job board's own site (LinkedIn, Indeed, Glassdoor): see BOARD_HOSTS. */
export function onBoard(url: string): boolean {
  try {
    return BOARD_HOSTS.test(new URL(url).hostname);
  } catch {
    return false;
  }
}

/** LinkedIn's Easy Apply modal (or one like it) holding at least one field. */
function easyApplyDialog(doc: Document): boolean {
  return [...doc.querySelectorAll("[role=dialog]")].some((d) =>
    (d.matches("[class*=easy-apply]") || !!d.querySelector("[class*=easy-apply]")) && shown(d) && formSignals(d).fields > 0);
}

/**
 * The frame holds an application form: never with a rendered password field (sign-in, sign-up); otherwise an
 * Easy Apply dialog with fields, or an apply URL (on a job board, only the board's own apply flows), or, off
 * the boards, at least 3 visible fields with a file input or a submit button. Synchronous and cheap: nothing
 * is opened or probed.
 */
export function isApplicationForm(doc: Document, url: string = doc.location?.href ?? ""): boolean {
  if (hasPassword(doc)) return false;
  if (easyApplyDialog(doc)) return true;
  if (onBoard(url)) return BOARD_APPLY_PATTERNS.some((p) => p.test(url));
  if (APPLY_PATTERNS.some((p) => p.test(url))) return true;
  const s = formSignals(doc);
  return s.fields >= 3 && (s.file || s.submit);
}

/** The frame shows Workday's "Autofill with Resume" step (WORKDAY_AUTOFILL). */
export const autofillStep = (doc: Document): boolean => !!doc.querySelector(WORKDAY_AUTOFILL);

/** The job the user has selected on a results page (LinkedIn currentJobId, Indeed vjk). */
export function selectedHint(url: string): string | null {
  try {
    const q = new URL(url).searchParams;
    return q.get("currentJobId") || q.get("vjk") || null;
  } catch {
    return null;
  }
}

/** Polls location.href every 500 ms (single-page apps change URL without a load). */
export function watchUrl(cb: (url: string) => void): () => void {
  let last = location.href;
  const id = setInterval(() => {
    if (location.href !== last) {
      last = location.href;
      cb(last);
    }
  }, 500);
  return () => clearInterval(id);
}
