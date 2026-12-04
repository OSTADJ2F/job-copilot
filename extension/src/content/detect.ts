import { APPLY_PATTERNS, BOARD_APPLY_PATTERNS, BOARD_HOSTS, POSTING_PATTERNS, POSTING_SHOWN, WORKDAY_AUTOFILL } from "./sites";
import { jsonLd, visibleMainText } from "./pagetext";
import { formSignals, hasPassword, shown } from "./snapshot";

function hasJobPostingType(node: unknown): boolean {
  if (Array.isArray(node)) return node.some(hasJobPostingType);
  if (!node || typeof node !== "object") return false;
  const o = node as Record<string, unknown>;
  const t = o["@type"];
  if (t === "JobPosting" || (Array.isArray(t) && t.includes("JobPosting"))) return true;
  return hasJobPostingType(o["@graph"]);
}

/**
 * The page is a job posting: a known site's posting URL, schema.org JobPosting data (JSON-LD or microdata), or, on
 * any site but the job boards (whose URLs decide), a page that reads like one (looksLikePosting). `text` is the
 * page's visible text when the caller has it. A page let through wrongly costs one Claude call, which then answers
 * that there is no posting; a posting missed is never read, so the bar is low.
 */
export function isPosting(doc: Document, url: string, text?: string): boolean {
  if (POSTING_PATTERNS.some((p) => p.test(url))) return true;
  if (jsonLd(doc).some(hasJobPostingType) || doc.querySelector('[itemtype*="schema.org/JobPosting" i]')) return true;
  return !onBoard(url) && looksLikePosting(doc, url, text ?? visibleMainText(doc));
}

// ---- a posting on a site no pattern knows, from what the page says

/** A posting's section headings, each a line of its own (English and French). */
const SECTION = new RegExp("^(?:" + [
  "about (?:the|this) (?:role|job|position|opportunity)", "the role", "your role", "role (?:overview|summary)",
  "(?:job|position) (?:description|summary|overview|details|duties)", "duties", "(?:key |main |your )?responsibilities",
  "what you(?:'|’| wi)ll (?:do|bring|need|work on)", "what we(?:'|’)re looking for", "what we are looking for",
  "who you are", "about you",
  "(?:key |minimum |basic |preferred |required |desired |additional |essential |core |job )?(?:qualifications|requirements|competencies)",
  "(?:required |key |essential |core )skills", "skills (?:and|&) (?:experience|qualifications)", "must[- ]haves?", "nice[- ]to[- ]haves?",
  "bonus points", "what we offer", "(?:benefits|perks)(?: (?:and|&) (?:perks|benefits))?",
  "description du poste", "(?:vos |principales )?responsabilités", "tâches", "exigences", "profil recherché",
  "compétences requises", "qualifications requises", "avantages", "ce que nous offrons",
].join("|") + ")\\s*:?$", "i");
/** A control that applies for a job (worth more than a bare "Apply", which also applies coupons and filters). */
const APPLY_JOB = /^(?:apply (?:now|online|today|here)|apply for (?:this|the) (?:job|position|role|opening)|easy apply|quick apply|(?:submit|start) (?:your |an |my )?application|i(?:'|’)m interested|postuler(?: maintenant)?|soumettre (?:ma |votre )?candidature)$/i;
const APPLY_BARE = /^apply$/i;
const CONTROLS = "a, button, [role=button], input[type=submit], input[type=button]";
const TERMS = /\b(?:full[- ]time|part[- ]time|permanent|fixed[- ]term|contract|temporary|internship|co-?op|temps (?:plein|partiel))\b|(?:\$|€|£)\s?\d[\d,.]*\s?k?\b[^\n]{0,30}?\b(?:an hour|per hour|a year|per year|per annum|annually|de l'heure|par an(?:née)?)\b|\b(?:salary|pay range|salaire|rémunération)\b/i;
const URL_WORDS = /(?:^|[/_.-])(?:jobs?|careers?|positions?|openings?|vacanc(?:y|ies)|postings?|opportunit(?:y|ies)|requisitions?|hiring|emplois?|carrieres?|carrières|offres?|postes?)(?:[/_.-]|$)/i;
const URL_IDS = /[?&](?:gh_jid|job_?id|jid|posting_?id|req_?id|requisition_?id|position_?id|vacancy_?id)=/i;
const TITLE_WORDS = /\b(?:jobs?|careers?|hiring|position|opening|vacancy|emploi|poste|carrière)\b/i;

/**
 * Reads like a job posting: at least one posting section heading, and a score of 4 from the section headings (1
 * each, up to 4), a control that applies for a job (2; a bare "Apply" 1), a job word or job ID in the URL (2),
 * employment terms or pay (1), and a job word in the page title (1).
 */
export function looksLikePosting(doc: Document, url: string, text: string): boolean {
  const sections = new Set<string>();
  for (const raw of text.split("\n")) {
    const line = raw.replace(/^[\s•·*–—-]+/, "").trim();
    if (line.length <= 60 && SECTION.test(line)) sections.add(line.toLowerCase().replace(/\s*:$/, ""));
  }
  if (sections.size === 0) return false;
  let apply = 0;
  const controls = doc.querySelectorAll<HTMLElement>(CONTROLS);
  for (let i = 0; i < controls.length && i < 2000 && apply < 2; i++) {
    const c = controls[i];
    const words = (c.innerText || (c as HTMLInputElement).value || c.getAttribute("aria-label") || "").replace(/\s+/g, " ")
      .replace(/^[^\p{L}]+|[^\p{L}]+$/gu, "");   // "Apply now »", "→ Apply"
    if (APPLY_JOB.test(words)) apply = 2;
    else if (APPLY_BARE.test(words)) apply = Math.max(apply, 1);
  }
  let where = "";
  try {
    const u = new URL(url);
    where = u.hostname + u.pathname;
    if (URL_IDS.test(u.search)) where += "/job/";
  } catch { /* no URL to go by */ }
  const score = Math.min(sections.size, 4) + apply + (URL_WORDS.test(where) ? 2 : 0) + (TERMS.test(text) ? 1 : 0)
    + (TITLE_WORDS.test(doc.title) ? 1 : 0);
  return score >= 4;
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
