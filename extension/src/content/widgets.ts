import { labelsOf, norm, type Root } from "./labels";
import { deepActive, deepAll, dismiss, listboxOf, press, restoreFocus, settleClosed, shown, visibleOptions, waitFor } from "./snapshot";

/*
 * Per-kind setters and readers. Each setter goes through the page's own event paths, so framework state
 * follows: the native value setter plus input/change/blur (React's value tracker sees a change), a click
 * on a radio or checkbox, typing into a combobox and clicking its option. Nothing here clicks a submit,
 * next, continue, apply or send button (see `forbidden`).
 */

export type TextControl = HTMLInputElement | HTMLTextAreaElement;

/** An option or box the extension never chooses: consent is the user's alone. */
export { CONSENT } from "../shared/sig";
import { CONSENT } from "../shared/sig";
/** A question that asks for consent, whatever its kind: the answer is the user's alone. Keep in step with
 *  CONSENT_QUESTION in jobflow/helper/tasks/fill_plan.py. */
export const CONSENT_QUESTION = new RegExp([
  /\bI (hereby )?(agree|accept|consent|acknowledge|certify|confirm|understand)\b/,
  /\b(do|will) you (hereby )?(agree|accept|consent|acknowledge|certify|confirm)\b/,
  /\bconsent\b|privacy (policy|notice|statement)|terms (of|and) (use|service|conditions)/,
  /data (processing|retention) (consent|policy|agreement|notice)/,
  /\bprivacy acknowledg(e|ement)\b|\backnowledg(e|ement) (of|that)\b/,
].map((r) => r.source).join("|"), "i");
const NAV = /submit|next|continue|apply|send/i;
const BUTTONISH = "button, input[type=submit], input[type=button], input[type=image], input[type=reset], [role=button]";
const VALUE_TEXT = "[role=option], [role=combobox], [aria-haspopup=listbox]";   // their text is a value, not an action
const KEY_MS = 40;
const PICK_WAIT_MS = 2000;

export const fold = (s: string | null | undefined): string => norm(s).toLowerCase();
const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

let depth = 0;
/** Runs one of our own clicks. Chrome marks the input/change events a scripted click causes trusted, and
 *  they fire synchronously inside it, so `inOurClick()` tells them apart from the user's. */
export function ours(click: () => void): void {
  depth++;
  try { click(); } finally { depth--; }
}
export const inOurClick = (): boolean => depth > 0;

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
  return t === "submit" || t === "image" || t === "reset" || (e.type === "submit" && !!e.form);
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

/** A contenteditable: its text, then an input event. Each line is a text node and a line break is a <br>, built
 *  with DOM calls (never markup), so a multi-paragraph value keeps its lines. */
export function setEditable(el: HTMLElement, v: string): void {
  const doc = el.ownerDocument;
  el.replaceChildren(...v.split("\n").flatMap((line, i) => (i ? [doc.createElement("br"), doc.createTextNode(line)]
    : [doc.createTextNode(line)])));
  fireInput(el, v);
}

// ---- select

/** The options a select can be set to. */
export const choices = (el: HTMLSelectElement): HTMLOptionElement[] => [...el.options].filter((o) => !o.disabled);

/** Selects exactly `chosen` (a single select: its first), then input and change. */
export function setSelect(el: HTMLSelectElement, chosen: HTMLOptionElement[]): void {
  if (el.multiple) for (const o of choices(el)) o.selected = chosen.includes(o);
  else chosen[0].selected = true;
  el.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
  fireChange(el);
}

export const readSelect = (el: HTMLSelectElement): string[] => [...el.selectedOptions].map((o) => norm(o.text));

// ---- radio and checkbox

/** Puts a radio or checkbox in the `on` state as a user's click would: on the input itself (no focus, no
 *  scroll), then on its label if a page handler undid that. True when it ends in that state. */
export function setChecked(m: HTMLInputElement, on: boolean): boolean {
  if (forbidden(m)) return m.checked === on;   // a label click would reach the input, and so its button, too
  for (const target of [m, ...labelsOf(m)]) {
    if (m.checked === on) break;
    if (!forbidden(target)) ours(() => target.click());
  }
  return m.checked === on;
}

// ---- combobox

function clearText(el: TextControl): void {
  setNative(el, "");
  fireInput(el, null, "deleteContentBackward");
}

async function typeInto(el: TextControl, text: string): Promise<void> {
  const key = (type: string, k: string): boolean =>
    el.dispatchEvent(new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, composed: true }));
  if (el.value) clearText(el);
  let sofar = "";
  for (const ch of text) {
    key("keydown", ch);
    setNative(el, sofar += ch);
    fireInput(el, ch);
    key("keyup", ch);
    await sleep(KEY_MS);
  }
}

/** The option to click: text equal to the value, else the first starting with the value, else the one
 *  option starting with the value's first comma part ("Toronto" of "Toronto, Ontario"). Two or more such
 *  options are "ambiguous" ("Yes" of "Yes, I will relocate"), and nothing is picked. */
function pickOption(opts: HTMLElement[], value: string): HTMLElement | "ambiguous" | null {
  const texts = opts.map((o) => fold(o.innerText));
  const v = fold(value), head = fold(value.split(",")[0]);
  if (!v) return null;
  const i = [texts.indexOf(v), texts.findIndex((t) => t.startsWith(v))].find((n) => n >= 0);
  if (i !== undefined) return opts[i];
  const heads = head && head !== v ? opts.filter((_, j) => texts[j].startsWith(head)) : [];
  return heads.length > 1 ? "ambiguous" : heads[0] ?? null;
}

/** picked: an option was clicked (its text in `picked`). refused: the match is a consent option or sits in
 *  a submit/next button. ambiguous: see pickOption. unpicked: options were shown, none matched. no popup:
 *  nothing was shown, so the typed text is all there is (a free-text field). */
export type ComboOutcome = "picked" | "refused" | "ambiguous" | "unpicked" | "no popup";

/**
 * Opens the combobox: an editable input gets the value typed, 40 ms per key; a button, a div or a
 * read-only input is clicked open (as the snapshot probe does). Then waits up to 2 s for a visible
 * matching [role=option] and clicks it. When none is clicked though a popup showed, the typed query is
 * cleared and Escape closes the popup. Focus goes back where it was, without scrolling.
 */
export async function setCombo(el: HTMLElement, value: string): Promise<{ outcome: ComboOutcome; picked: string }> {
  const doc = el.ownerDocument;
  const before = deepActive(doc);
  const old = new Set(deepAll(doc, "[role=option]"));
  let shownAny = false;
  const options = (): HTMLElement[] => {   // its own listbox, else options that appeared since we started
    const lb = listboxOf(el);
    const o = lb ? visibleOptions(lb) : deepAll(doc, "[role=option]").filter((x) => !old.has(x) && shown(x));
    shownAny ||= o.length > 0;
    return o;
  };
  const typing = (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && !el.readOnly;
  if (typing) {
    el.focus({ preventScroll: true });
    await typeInto(el, value);
  } else if (el.getAttribute("aria-expanded") !== "true") ours(() => press(el));
  const pick = await waitFor(el, () => { const p = pickOption(options(), value); return p === "ambiguous" ? null : p; },
    PICK_WAIT_MS) ?? pickOption(options(), value);   // still ambiguous after the wait
  const expanded = (): boolean => el.getAttribute("aria-expanded") === "true";
  if (pick && pick !== "ambiguous" && !forbidden(pick) && !CONSENT.test(pick.innerText)) {
    const picked = norm(pick.innerText);
    ours(() => press(pick, false));
    await settleClosed(el);
    restoreFocus(el, before);
    return { outcome: "picked", picked };
  }
  const popup = shownAny || expanded();
  if (popup && typing) clearText(el as TextControl);   // an unpicked query never stays in the box
  if (options().length || expanded()) await dismiss(el);
  restoreFocus(el, before);
  return { outcome: pick === "ambiguous" ? "ambiguous" : pick ? "refused" : popup ? "unpicked" : "no popup", picked: "" };
}
