/*
 * Label text for form fields. Precedence: <label for> or a wrapping label, aria-labelledby, aria-label,
 * a group's fieldset legend, then the nearest preceding text within 3 ancestors.
 */

export type Root = Document | ShadowRoot;

/** Elements whose text is never a label: scripts, controls and option lists. */
export const NO_TEXT = "script, style, noscript, template, select, option, textarea, button, input, [role=listbox]";

export const norm = (s: string | null | undefined): string => (s ?? "").replace(/\s+/g, " ").trim();
/** A label without required marks or a trailing colon. */
export const clean = (s: string): string => norm(s.replace(/✱/g, "")).replace(/^\*\s*/, "").replace(/[\s*:]+$/, "");
const inline = (el: Element): boolean => /^(inline|contents)/.test(getComputedStyle(el).display);

/** Rendered text of `root` as lines (block elements break lines), up to `stop`, without `skip`ped
 *  elements. Text inside aria-hidden parts is dropped, except required marks. */
export function lines(root: Element, stop?: Element, skip?: (el: Element) => boolean): string[] {
  const out = [""];
  let done = false;
  const walk = (n: Node, ariaHidden: boolean): void => {
    if (done) return;
    if (n === stop) { done = true; return; }
    if (n.nodeType === Node.TEXT_NODE) {
      if (!ariaHidden || /^[\s*✱]*$/.test(n.textContent ?? "")) out[out.length - 1] += n.textContent;
      return;
    }
    if (!(n instanceof HTMLElement) || n.matches(NO_TEXT) || skip?.(n)
      || (n !== root && !n.checkVisibility({ visibilityProperty: true }))) return;
    const block = n.tagName === "BR" || !inline(n);
    if (block) out.push("");
    for (const c of n.childNodes) walk(c, ariaHidden || n.getAttribute("aria-hidden") === "true");
    if (block) out.push("");
  };
  walk(root, false);
  return out.map(norm).filter(Boolean);
}

export function labelsOf(el: HTMLElement): HTMLElement[] {
  const own = (el as HTMLInputElement).labels;
  if (own?.length) return [...own];
  if (!el.id) return [];
  return [...(el.getRootNode() as Root).querySelectorAll<HTMLElement>(`label[for="${CSS.escape(el.id)}"]`)];
}

/** A wrapping label's first line before its control (the rest is the widget's own text), else all of it. */
const labelText = (label: HTMLElement, el: HTMLElement): string =>
  (label.contains(el) && lines(label, el)[0]) || lines(label).join(" ");

/** Text of the elements an ID-list attribute (aria-labelledby, aria-describedby) points to. */
export function idText(el: Element, attr: string): string {
  const root = el.getRootNode() as Root;
  return (el.getAttribute(attr) ?? "").split(/\s+/).filter(Boolean).map((id) => root.getElementById(id))
    .map((e) => (e ? lines(e).join(" ") || e.textContent || "" : "")).join(" ");
}

function ariaName(el: Element): string {
  const by = idText(el, "aria-labelledby");
  return norm(by) ? by : el.getAttribute("aria-label") ?? "";
}

/** The nearest rendered text before `anchor` within the 3rd ancestor of `base`, as the line holding it.
 *  Buttons, options and the labels of other controls don't count. */
function preceding(anchor: Element, base: Element): string {
  let scope = base;
  for (let i = 0; i < 3 && scope.parentElement; i++) scope = scope.parentElement;
  const walker = anchor.ownerDocument.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  walker.currentNode = anchor;
  for (let t = walker.previousNode(); t; t = walker.previousNode()) {
    const p = t.parentElement;
    if (!p || !norm(t.textContent).replace(/[*✱:]/g, "") || p.closest(`${NO_TEXT}, [aria-hidden=true]`)
      || p.closest("label")?.control || !p.checkVisibility({ visibilityProperty: true })) continue;
    let line: Element = p;
    while (line !== scope && line.parentElement && inline(line)) line = line.parentElement;
    return (line.contains(anchor) ? lines(line, anchor) : lines(line)).at(-1) ?? "";
  }
  return "";
}

/** Last resort: the first line of text around the field. */
function around(el: Element): string {
  let a: Element | null = el.parentElement;
  for (let i = 0; i < 3 && a; i++, a = a.parentElement) {
    const first = lines(a)[0];
    if (first) return first;
  }
  return "";
}

/** Raw label of a single field (required marks still in it). */
export function singleLabel(el: HTMLElement): string {
  for (const l of labelsOf(el)) {
    const t = labelText(l, el);
    if (t) return t;
  }
  const aria = ariaName(el);
  if (norm(aria)) {   // a part of a named group, like a date's "Month", reads "<group> (<part>)"
    const group = el.parentElement?.closest("[role=group]");
    const name = group ? clean(ariaName(group)) : "";
    return name && name !== clean(aria) ? `${name} (${clean(aria)})` : aria;
  }
  return preceding(el, el) || el.getAttribute("placeholder") || el.getAttribute("title") || around(el);
}

export function commonAncestor(els: Element[]): Element {
  let a = els[0];
  while (a.parentElement && !els.every((e) => a.contains(e))) a = a.parentElement;
  return a;
}

/** Raw label of a radio or checkbox group: its box's ARIA name or legend, else the text before it. */
export function groupLabel(members: HTMLInputElement[]): string {
  const box = members[0].closest("fieldset, [role=radiogroup], [role=group]");
  if (box && members.every((m) => box.contains(m))) {
    const legend = box.querySelector(":scope > legend");
    const t = ariaName(box) || (legend ? lines(legend).join(" ") : "");
    if (norm(t)) return t;
  }
  return preceding(members[0], commonAncestor(members));
}

/** The text of one option in a radio or checkbox group. */
export function optionLabel(m: HTMLInputElement): string {
  for (const l of labelsOf(m)) {
    const t = clean(labelText(l, m));
    if (t) return t;
  }
  return clean(ariaName(m)) || m.value;
}
