import type { Field } from "../shared/types";
import { deepAll, describedField, listboxOf, onDescribed } from "./snapshot";
import { fieldElement, groupMembers, inOurClick } from "./widgets";

/*
 * The user's own edits, so a fill or refill leaves them alone. trackUserEdits (started at content-script load)
 * records trusted input, change, click and keydown events: by field ID once a snapshot tagged the field, and by
 * element whenever, so an edit made before the first snapshot counts too (and its ID joins the edited ones when a
 * snapshot tags it). Tab, modifier keys and Escape don't count; events inside one of our own clicks are ours.
 */

const NOT_EDITS = new Set(["Tab", "Shift", "Control", "Alt", "Meta", "Escape"]);   // moving around, not answering
/** Form controls and ARIA widgets: what a user edits, tagged by a snapshot yet or not. */
const WIDGET = "input, select, textarea, [contenteditable]:not([contenteditable=false]), [role=combobox], [role=checkbox],"
  + " [role=radio], [role=switch], [role=textbox], [role=spinbutton], [role=slider], [aria-haspopup=listbox]";
const OWNERS = "[role=combobox], [aria-haspopup=listbox], [aria-controls], [aria-owns], [aria-expanded]";
const edited = new Set<string>();
const touched = new WeakSet<Element>();
let tracking = false;

/** The field an event belongs to: the nearest element on its path with data-jc-id or data-jc-group, or for
 *  an option in a popup, the combobox whose listbox that is. */
function fieldOf(e: Event): string | null {
  for (const n of e.composedPath()) {
    if (!(n instanceof HTMLElement)) continue;
    const id = n.getAttribute("data-jc-id") ?? n.getAttribute("data-jc-group");
    if (id) return id;
    if (n.getAttribute("role") === "listbox") {
      const owner = deepAll(n.ownerDocument, "[data-jc-id]").find((c) => listboxOf(c) === n);
      return owner?.getAttribute("data-jc-id") ?? null;
    }
  }
  return null;
}

/** The element an event edits, tagged or not: the first control or widget on its path, a label's control, or
 *  for an option in a popup the widget whose listbox that is. */
function touchedBy(e: Event): Element | null {
  for (const n of e.composedPath()) {
    if (!(n instanceof HTMLElement)) continue;
    if (n.matches(WIDGET)) return n;
    if (n instanceof HTMLLabelElement && n.control) return n.control;
    if (n.getAttribute("role") === "listbox") return deepAll(n.ownerDocument, OWNERS).find((c) => listboxOf(c) === n) ?? null;
  }
  return null;
}

/** Starts recording the user's edits in this frame (once). */
export function trackUserEdits(): void {
  if (tracking) return;
  tracking = true;
  const note = (e: Event): void => {
    if (!e.isTrusted || inOurClick() || (e instanceof KeyboardEvent && NOT_EDITS.has(e.key))) return;
    const id = fieldOf(e);
    if (id) edited.add(id);
    const el = touchedBy(e);
    if (el) touched.add(el);
  };
  for (const type of ["input", "change", "click", "keydown"]) document.addEventListener(type, note, true);
  // an element edited before a snapshot tagged it: its new ID is the user's too, so a re-render keeps it theirs
  onDescribed((fields) => { for (const f of fields) if (!edited.has(f.id) && userEdited(f.id)) edited.add(f.id); });
}

/** The user edited this field: by its ID, or any element of its widget (the field, its group's inputs, its
 *  combobox wrapper, the controls inside it), whenever that happened. */
export function userEdited(id: string): boolean {
  if (edited.has(id)) return true;
  const el = fieldElement(id);
  if (!el) return false;
  const wrap = el.parentElement?.closest("[role=combobox]");
  return [el, ...(wrap ? [wrap] : []), ...groupMembers(el, id), ...el.querySelectorAll(WIDGET)].some((p) => touched.has(p));
}

/** The user edited this field, or a field the page has since rendered again as this one (gone from the page,
 *  same kind, label and section: a step the user went back to). */
export function userOwns(field: Field): boolean {
  if (userEdited(field.id)) return true;
  for (const id of edited) {
    const was = describedField(id);
    if (was && was.kind === field.kind && was.label === field.label && was.section === field.section && !fieldElement(id)) return true;
  }
  return false;
}
