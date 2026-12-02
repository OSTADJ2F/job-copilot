import type { Field } from "../shared/types";
import { commonAncestor, labelsOf } from "./labels";
import { groupMembers } from "./widgets";

/*
 * What field fix may touch, and what Claude is shown, for one field.
 * Widget root: the highest ancestor of the field (of all its options, for a group) that holds no other
 * form control, is at most HTML_CAP characters, and is not a form, fieldset, body or html. Actions may
 * touch only elements inside the widget roots, the field's labels, and (see actions.ts) the options of its
 * own listbox. A single field with no such ancestor has its own element as the root. A group whose common
 * ancestor is crowded or a boundary element has no shared root: its roots are its options and their
 * labels, and Claude is shown just those fragments.
 */

export const HTML_CAP = 8000;
const BOUNDARY = new Set(["FORM", "FIELDSET", "BODY", "HTML"]);
const CONTROLS = "input:not([type=hidden]), select, textarea, [role=combobox], button[aria-haspopup=listbox],"
  + " [role=checkbox], [role=radio], [role=switch], [role=slider], [role=spinbutton], [role=textbox],"
  + " [contenteditable]:not([contenteditable=false])";

export interface FieldScope {
  /** Where selectors are looked up (never a permission: see `roots`). */
  lookup: HTMLElement;
  /** The elements an action may touch, with everything inside them. */
  roots: HTMLElement[];
  /** The context shown to Claude, at most HTML_CAP characters. */
  html: string;
}

/** Another form control inside `box`, other than the field's own parts. */
function crowded(box: Element, own: HTMLElement[]): boolean {
  return [...box.querySelectorAll(CONTROLS)].some((c) => !own.some((m) => m === c || m.contains(c) || c.contains(m)));
}

const fits = (box: HTMLElement): boolean => !BOUNDARY.has(box.tagName) && box.outerHTML.length <= HTML_CAP;

/** The widget root of the elements `own` (one field's parts), or null when they share none. */
export function widgetRoot(own: HTMLElement[]): HTMLElement | null {
  let root: HTMLElement | null = own.length === 1 ? own[0] : commonAncestor(own) as HTMLElement;
  if (own.length > 1 && (!fits(root) || crowded(root, own))) return null;
  for (let p = root.parentElement; p && fits(p) && !crowded(p, own); p = p.parentElement) root = p;
  return root;
}

/** The field's labels that are not inside `root`. */
const outerLabels = (el: HTMLElement, root: HTMLElement): HTMLElement[] => labelsOf(el).filter((l) => !root.contains(l));

/** A window of `root`'s HTML of at most `cap` characters, around the field's own opening tag. */
function windowOf(root: HTMLElement, el: HTMLElement, cap: number): string {
  const html = root.outerHTML;
  if (html.length <= cap) return html;
  const open = (el.cloneNode(false) as HTMLElement).outerHTML.replace(/<\/[^>]+>$/, "");   // its own tag, attributes included
  const at = Math.max(0, html.indexOf(open));
  const start = Math.max(0, Math.min(html.length - cap, at - cap / 2));
  return html.slice(start, start + cap);
}

export function scopeOf(field: Field, el: HTMLElement): FieldScope {
  const group = field.kind === "radio" || field.kind === "checkbox_group" ? groupMembers(el, field.id) : [];
  if (group.length) {
    const root = widgetRoot(group);
    if (root) return { lookup: root, roots: [root], html: windowOf(root, group[0], HTML_CAP) };
    const parts = group.flatMap((m) => {
      const wrap = m.closest("label");
      return wrap ? [wrap] : [m, ...labelsOf(m)];
    });
    const unique = [...new Set(parts)];
    return { lookup: commonAncestor(group) as HTMLElement, roots: [...unique, ...group],
      html: unique.map((e) => e.outerHTML).join("\n").slice(0, HTML_CAP) };
  }
  const root = widgetRoot([el]) ?? el;
  const labels = outerLabels(el, root);
  const lead = labels.map((l) => l.outerHTML).join("\n").slice(0, HTML_CAP / 2);
  const body = windowOf(root, el, HTML_CAP - (lead ? lead.length + 1 : 0));
  return { lookup: root, roots: [root, ...labels], html: lead ? `${lead}\n${body}` : body };
}

/** The roots for an element whose field is not known to be a group. */
export const defaultRoots = (el: HTMLElement): HTMLElement[] => {
  const root = widgetRoot([el]) ?? el;
  return [root, ...outerLabels(el, root)];
};
