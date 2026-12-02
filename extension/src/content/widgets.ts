import { labelsOf, norm, type Root } from "./labels";
import { deepActive, deepAll, dismiss, listboxOf, press, restoreFocus, settleClosed, shown, visibleOptions, waitFor } from "./snapshot";

/*
 * Per-kind setters and readers. Each setter goes through the page's own event paths, so framework state
 * follows: the native value setter plus input/change/blur (React's value tracker sees a change), a click
 * on a radio or checkbox, typing into a combobox and clicking its option. Nothing here clicks a submit,
 * next, continue, apply or send button (see `forbidden`).
 */

export type TextControl = HTMLInputElement | HTMLTextAreaElement;

const NAV = /submit|next|continue|apply|send/i;
const BUTTONISH = "button, input[type=submit], input[type=button], input[type=image], input[type=reset], [role=button]";
const VALUE_TEXT = "[role=option], [role=combobox], [aria-haspopup=listbox]";   // their text is a value, not an action
const KEY_MS = 40;
const PICK_WAIT_MS = 2000;

export const fold = (s: string | null | undefined): string => norm(s).toLowerCase();
const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** The element carrying data-jc-id="<id>" in this document, open shadow roots included. */
export function fieldElement(id: string, doc: Document = document): HTMLElement | null {
  const sel = `[data-jc-id="${CSS.escape(id)}"]`;
  return doc.querySelector<HTMLElement>(sel) ?? deepAll(doc, sel)[0] ?? null;
}

/** A radio or checkbox group's member inputs, in option order. */
export const groupMembers = (anchor: HTMLElement, id: string): HTMLInputElement[] =>
  [...(anchor.getRootNode() as Root).querySelectorAll<HTMLInputElement>(`[data-jc-group="${CSS.escape(id)}"]`)];

function submitType(e: Element): boolean {
  if (!(e instanceof HTMLButtonElement || e instanceof HTMLInputElement)) return false;
  const t = (e.getAttribute("type") ?? "").toLowerCase();
  return t === "submit" || t === "image" || (e.type === "submit" && !!e.form);
}

/** Never clicked: a submit-type control, or a button whose text reads submit, next, continue, apply or
 *  send. Ancestors count too, since a click inside a button activates the button. */
export function forbidden(el: Element): boolean {
  for (let e: Element | null = el; e; e = e.parentElement) {
    if (submitType(e)) return true;
    if (e.matches(BUTTONISH) && !e.matches(VALUE_TEXT)
      && NAV.test(norm((e as HTMLElement).innerText || (e as HTMLInputElement).value || e.getAttribute("aria-label")))) return true;
  }
  return false;
}

/** Index of the text equal to `v`: exact first, then case-insensitive; -1 when none. */
export function matchText(texts: string[], v: string): number {
  const exact = texts.findIndex((t) => norm(t) === norm(v));
  return exact >= 0 ? exact : texts.findIndex((t) => fold(t) === fold(v));
}

// ---- text

function setNative(el: TextControl, v: string): void {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, v);
}

const fireInput = (el: Element, data: string | null, inputType = "insertText"): boolean =>
  el.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, inputType, data }));
const fireChange = (el: Element): boolean => el.dispatchEvent(new Event("change", { bubbles: true }));

/** The prototype's value setter (an instance setter such as React's tracker is bypassed), then input,
 *  change and blur, as at the end of a user's edit. focusout is React's onBlur. */
export function setText(el: TextControl, v: string): void {
  setNative(el, v);
  fireInput(el, v);
  fireChange(el);
  el.dispatchEvent(new FocusEvent("blur", { composed: true }));
  el.dispatchEvent(new FocusEvent("focusout", { bubbles: true, composed: true }));
}

/** A contenteditable: its text, then an input event. */
export function setEditable(el: HTMLElement, v: string): void {
  el.textContent = v;
  fireInput(el, v);
}

// ---- select

/** Selects the options whose text matches each wanted value. False, with nothing changed, when one has no match. */
export function setSelect(el: HTMLSelectElement, wanted: string[]): boolean {
  const opts = [...el.options].filter((o) => !o.disabled);
  const picks = wanted.map((w) => matchText(opts.map((o) => o.text), w));
  if (!picks.length || picks.includes(-1)) return false;
  if (el.multiple) opts.forEach((o, i) => { o.selected = picks.includes(i); });
  else opts[picks[0]].selected = true;
  el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
  fireChange(el);
  return true;
}

export const readSelect = (el: HTMLSelectElement): string[] => [...el.selectedOptions].map((o) => norm(o.text));

// ---- radio and checkbox

/** Puts a radio or checkbox in the `on` state as a user's click would: on the input itself (no focus, no
 *  scroll), then on its label if a page handler undid that. True when it ends in that state. */
export function setChecked(m: HTMLInputElement, on: boolean): boolean {
  for (const target of [m, ...labelsOf(m)]) {
    if (m.checked === on) break;
    if (!forbidden(target)) target.click();
  }
  return m.checked === on;
}

// ---- combobox

async function typeInto(el: TextControl, text: string): Promise<void> {
  const key = (type: string, k: string): boolean =>
    el.dispatchEvent(new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, composed: true }));
  if (el.value) { setNative(el, ""); fireInput(el, null, "deleteContentBackward"); }
  let sofar = "";
  for (const ch of text) {
    key("keydown", ch);
    setNative(el, sofar += ch);
    fireInput(el, ch);
    key("keyup", ch);
    await sleep(KEY_MS);
  }
}

/** The option to click: text equal to the value, else the first starting with the value, else the first
 *  starting with the value's first comma part ("Toronto" of "Toronto, Ontario"). */
function pickOption(opts: HTMLElement[], value: string): HTMLElement | null {
  const texts = opts.map((o) => fold(o.innerText));
  const v = fold(value), head = fold(value.split(",")[0]);
  const i = [texts.indexOf(v), texts.findIndex((t) => t.startsWith(v)), head ? texts.findIndex((t) => t.startsWith(head)) : -1]
    .find((n) => n >= 0);
  return i === undefined ? null : opts[i];
}

export interface ComboPick { picked: string | null; refused: boolean }

/**
 * Opens the combobox: an editable input gets the value typed, 40 ms per key; a button, a div or a
 * read-only input is clicked open (as the snapshot probe does). Then waits up to 2 s for a visible
 * matching [role=option] and clicks it, or presses Escape if a popup is open. An option inside a
 * submit/next button is never clicked (`refused`). Focus goes back where it was, without scrolling.
 */
export async function setCombo(el: HTMLElement, value: string): Promise<ComboPick> {
  const doc = el.ownerDocument;
  const before = deepActive(doc);
  const old = new Set(deepAll(doc, "[role=option]"));
  const options = (): HTMLElement[] => {   // its own listbox, else options that appeared since we started
    const lb = listboxOf(el);
    return lb ? visibleOptions(lb) : deepAll(doc, "[role=option]").filter((o) => !old.has(o) && shown(o));
  };
  if ((el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && !el.readOnly) {
    el.focus({ preventScroll: true });
    await typeInto(el, value);
  } else if (el.getAttribute("aria-expanded") !== "true") press(el);
  const opt = await waitFor(el, () => pickOption(options(), value), PICK_WAIT_MS);
  const refused = !!opt && forbidden(opt);
  if (opt && !refused) {
    press(opt, false);
    await settleClosed(el);
  } else if (options().length || el.getAttribute("aria-expanded") === "true") await dismiss(el);
  restoreFocus(el, before);
  return { picked: opt && !refused ? norm(opt.innerText) : null, refused };
}
