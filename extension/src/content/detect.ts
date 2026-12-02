import { POSTING_PATTERNS } from "./sites";
import { jsonLd } from "./pagetext";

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
