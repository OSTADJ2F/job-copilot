import { lines } from "./labels";

const CHROME = "nav, header, footer, aside, [role=navigation], [role=banner]";
const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"]);

/** Cut to at most cap UTF-16 units without splitting a surrogate pair. */
function truncate(s: string, cap: number): string {
  if (s.length <= cap) return s;
  let end = cap;
  const c = s.charCodeAt(end - 1);
  if (c >= 0xd800 && c <= 0xdbff) end -= 1; // lone high surrogate at the cut
  return s.slice(0, end);
}

/** Chrome regions are page furniture; the same tags inside main/article are content (e.g. a posting's header). */
function isChrome(el: Element): boolean {
  return el.matches(CHROME) && !el.parentElement?.closest("main, article");
}

/** Read-only walk of the live DOM that skips chrome regions. */
function mainText(doc: Document): string {
  const body = doc.body;
  if (!body) return "";
  const chromes = Array.from(body.querySelectorAll(CHROME)).filter(isChrome);
  const pieces: string[] = [];
  const walk = (el: HTMLElement): void => {
    if (SKIP_TAGS.has(el.tagName) || isChrome(el)) return;
    if (!chromes.some((c) => c !== el && el.contains(c))) {
      const t = el.innerText?.trim(); // innerText respects visibility
      if (t) pieces.push(t);
      return;
    }
    if (!el.checkVisibility()) return;
    for (const n of Array.from(el.childNodes)) {
      if (n.nodeType === Node.TEXT_NODE) {
        const t = n.textContent?.trim();
        if (t) pieces.push(t);
      } else if (n instanceof HTMLElement) walk(n);
    }
  };
  walk(body);
  return pieces.join("\n");
}

/** Visible text of the page. Over the cap, navigation chrome is dropped first, then the text is truncated. */
export function visibleMainText(doc: Document, cap = 60000): string {
  const full = doc.body?.innerText ?? "";
  if (full.length <= cap) return full;
  return truncate(mainText(doc), cap);
}

/** What a form says, rather than the page: its controls, labels, legends, options and lists. */
const FORM_TEXT = "label, legend, [role=option], [role=listbox], [role=combobox], [contenteditable]:not([contenteditable=false])";

/** The page's visible text without what its form says (see FORM_TEXT; inputs, selects, textareas and buttons
 *  never count), so "LinkedIn URL" or "Check this box" never names a company. */
export function formFreeText(doc: Document, cap = 60000): string {
  return doc.body ? truncate(lines(doc.body, undefined, (el) => el.matches(FORM_TEXT)).join("\n"), cap) : "";
}

/** The first 10 shown h1-h3 headings' text. */
export function headingsOf(doc: Document): string[] {
  return [...doc.querySelectorAll<HTMLElement>("h1, h2, h3")].filter((h) => h.checkVisibility())
    .map((h) => h.innerText.replace(/\s+/g, " ").trim()).filter(Boolean).slice(0, 10);
}

/** Every parsed application/ld+json block; invalid ones are skipped. */
export function jsonLd(doc: Document): object[] {
  const out: object[] = [];
  for (const s of doc.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const v = JSON.parse(s.textContent ?? "");
      if (v && typeof v === "object") out.push(v);
    } catch {
      /* skip invalid block */
    }
  }
  return out;
}
