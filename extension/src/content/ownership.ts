import type { Field, Owner, Source } from "../shared/types";
import { deepAll, describedField, listboxOf, onDescribed, readValue } from "./snapshot";
import { checkValue, type Value } from "./verify";
import { fieldElement, groupMembers, inOurClick } from "./widgets";

/*
 * Who a field's value belongs to (spec §5.3): the user's value always wins.
 *
 * The user's own edits, so a fill or refill leaves them alone. trackUserEdits (started at content-script load)
 * records trusted input, change, click (not one into a text field) and keydown events: by field ID once a snapshot tagged the field, and by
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

/** The field (by ID, once tagged) and the control an event belongs to. */
export function eventTarget(e: Event): { id: string | null; el: Element | null } {
  return { id: fieldOf(e), el: touchedBy(e) };
}
const NOT_TEXT = new Set(["checkbox", "radio", "file", "button", "submit", "reset", "image", "range", "color", "hidden"]);
/** A control the user types into: clicking into one is moving the caret or reading it, not answering. */
export function typedInto(el: Element | null): boolean {
  if (!el) return false;
  if (el instanceof HTMLTextAreaElement) return true;
  if (el instanceof HTMLInputElement) return !NOT_TEXT.has(el.type);
  if (el instanceof HTMLElement && el.isContentEditable) return true;
  return ["textbox", "spinbutton"].includes(el.getAttribute("role") ?? "");
}
/** A pointer press that only puts the caret in a text field (spec §5.3 amended: typing takes a field, a click does not). */
export const onlyFocus = (e: Event): boolean => (e.type === "pointerdown" || e.type === "click") && typedInto(touchedBy(e));

/** Moving around, or the badge's own key (Alt+J opens a field's popover): not answering. */
export const notAnEdit = (e: Event): boolean => e instanceof KeyboardEvent
  && (NOT_EDITS.has(e.key) || (e.altKey && !e.ctrlKey && !e.metaKey && (e.code === "KeyJ" || e.key === "j" || e.key === "J")));

/** Starts recording the user's edits in this frame (once). */
export function trackUserEdits(): void {
  if (tracking) return;
  tracking = true;
  const note = (e: Event): void => {
    if (!e.isTrusted || inOurClick() || notAnEdit(e) || onlyFocus(e)) return;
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

// ---- what the extension wrote, and whose a value is

/** Each value a fill put in a field (or found there already), with its document: what the résumé upload puts back
 *  when a site's résumé parser overwrites it (upload.ts), and how a value is known to be ours. `edited`: the user
 *  edited the value in the panel before it was written, so it is the user's answer. */
interface SetValue { value: Value; doc: string; source?: Source; edited?: boolean }
const setByUs = new Map<string, SetValue>();
export const valuesSet = (): ReadonlyMap<string, SetValue> => setByUs;
export function recordSet(id: string, value: Value, doc: string, source?: Source, edited?: boolean): void {
  setByUs.set(id, { value, doc, ...(source ? { source } : {}), ...(edited ? { edited: true } : {}) });
}
/** An undo: the value in the field is no longer the extension's. */
export function forgetSet(id: string): void { setByUs.delete(id); }

/** Option labels the extension ticked in each checkbox group: the only ones it ever unticks. */
const ticked = new Map<string, Set<string>>();
export const tickedByUs = (id: string): ReadonlySet<string> => ticked.get(id) ?? new Set();
export function markTicked(id: string, label: string, on: boolean): void {
  let s = ticked.get(id);
  if (!s) ticked.set(id, (s = new Set()));
  if (on) s.add(label); else s.delete(label);
}

const empty = (v: Field["value"]): boolean =>
  v === null || v === undefined || v === "" || v === false || (Array.isArray(v) && v.length === 0);

/** What the field holds now, read without opening anything. */
export function currentValue(field: Field, el: HTMLElement | null = fieldElement(field.id)): Field["value"] {
  if (!el) return null;
  const members = field.kind === "radio" || field.kind === "checkbox_group" ? groupMembers(el, field.id) : undefined;
  return readValue(field.kind, el, members);
}

/**
 * Whose the field's value is, decided just before a write: "extension" while it holds exactly what the extension
 * last wrote; "user" when a trusted edit was seen on it (whatever it holds now, empty included); "site" when it holds
 * something nobody here wrote or typed (a prefill, a résumé parser, the browser's autofill); "none" when empty.
 */
export function ownerOf(field: Field): Owner {
  const el = fieldElement(field.id);
  if (!el) return userOwns(field) ? "user" : "none";
  const set = setByUs.get(field.id);
  if (set && checkValue(field, el, set.value).ok) return "extension";
  if (userOwns(field)) return "user";
  return empty(currentValue(field, el)) ? "none" : "site";
}
