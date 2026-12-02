const CHROME = "nav, header, footer, aside, [role=navigation], [role=banner]";

/** Visible text of the page. Over the cap, navigation chrome is dropped first, then the text is truncated. */
export function visibleMainText(doc: Document, cap = 60000): string {
  let out = doc.body?.innerText ?? "";
  if (out.length <= cap) return out;
  // Subtract the chrome regions' text; the live page is never touched.
  const regions = Array.from(doc.querySelectorAll<HTMLElement>(CHROME));
  const top = regions.filter((el) => !regions.some((o) => o !== el && o.contains(el)));
  for (const el of top) {
    const t = el.innerText?.trim();
    if (t) out = out.replace(t, "");
  }
  out = out.replace(/\n{3,}/g, "\n\n").trim();
  return out.length > cap ? out.slice(0, cap) : out;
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
