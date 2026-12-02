import type { FixAction } from "../shared/types";
import { idText, labelsOf, norm, singleLabel } from "./labels";
import { listboxOf, press, shown, waitFor } from "./snapshot";
import { CONSENT, fold, forbidden, ours, setEditable, setSelect, setText, type TextControl } from "./widgets";

/*
 * runActions carries out the short list of actions Claude planned for one stubborn field.
 * Reach: an action's element is looked up inside the field's container, else inside the field's own
 * listbox (listboxOf the field element: its aria-controls / aria-owns list, or the one open list). A
 * selector can only ever match descendants of those two, and the element an action really lands on (a label
 * resolves to the control it names) must be inside one of them too.
 * Never acted on, however it is reached (its ancestors count too): a password input; a submit-type control
 * or a submit / next / continue / apply / send button; anything whose text reads as leaving or undoing the
 * step (back, cancel, delete, ...); a checkbox, radio, option or any short text that reads as consent; a
 * link, except an option of the field's own list. The options of that list are values, so the action-text
 * rule does not apply to them. Skipped actions are returned with the reason, not thrown.
 * Our own clicks run inside ours(), so they never count as the user's edits.
 */

export interface Skipped { action: FixAction; why: string }
export interface RunResult { ran: FixAction[]; skipped: Skipped[] }

export const ROUND_MS = 15000;
const DEFAULT_WAIT_MS = 2000;
const MAX_WAIT_MS = 5000;
const SETTLE_MS = 50;
const SHORT_TEXT = 60;
const CONSENT_TEXT = 80;
const INTERACTIVE = "input, button, a, select, textarea, summary, [role=checkbox], [role=radio], [role=switch], [role=option],"
  + " [role=button], [role=menuitem], [role=link], [role=tab]";
const ACTION = /\b(submit|next|continue|apply|send|back|previous|cancel|delete|remove|withdraw|save and exit|save & exit|sign out|log ?out|discard)\b/i;
const VALUE_TEXT = "[role=option], [role=combobox], [aria-haspopup=listbox]";   // their text is a value, not an action
const CONSENT_HOLDERS = "label, input, option, [role=checkbox], [role=radio], [role=switch], [role=option]";

const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** How long a wait_for waits: its timeout (default 2 s), at most 5 s, and never past what is left of the round. */
export const waitMs = (a: FixAction, left: number): number =>
  Math.max(0, Math.min(a.timeout_ms ?? DEFAULT_WAIT_MS, MAX_WAIT_MS, left));

class Scope {
  constructor(readonly container: Element, readonly field?: HTMLElement) {}

  /** The field's own list of options, while one is open. */
  listbox(): Element | null {
    try { return this.field ? listboxOf(this.field) : null; } catch { return null; }
  }

  inside(e: Element): boolean {
    return this.container.contains(e) || !!this.listbox()?.contains(e);
  }

  inList(e: Element): boolean {
    return !!this.listbox()?.contains(e);
  }

  /** The first element matching `sel` in the container (itself included), else in the field's own list. */
  find(sel: string): HTMLElement | null {
    try {
      const c = this.container;
      const hit = (c.matches(sel) ? c : c.querySelector(sel)) as HTMLElement | null;
      if (hit) return hit;
      const lb = this.listbox();
      return ((lb?.matches(sel) ? lb : lb?.querySelector(sel)) ?? null) as HTMLElement | null;
    } catch {
      return null;   // an invalid selector
    }
  }
}

/** The element a click, key or typing really lands on: a label's control, else the nearest control or button. */
function effective(el: HTMLElement): HTMLElement {
  const hit = el.closest<HTMLElement>(INTERACTIVE);
  const label = el.closest("label");
  if (label && (!hit || !label.contains(hit))) return label.control ?? el;
  return hit ?? el;
}

/** `el` and its ancestors up to `stop` (excluded; when `el` is `stop`, just `el`). */
const chain = (el: Element, stop: Element | null): Element[] => {
  const out: Element[] = [];
  for (let e: Element | null = el; e && (e !== stop || e === el); e = e.parentElement) {
    out.push(e);
    if (e === stop) break;
  }
  return out;
};

const isCheckable = (e: Element | null): boolean => e instanceof HTMLInputElement && /^(checkbox|radio)$/i.test(e.type);
const isField = (e: Element): boolean => e instanceof HTMLInputElement || e instanceof HTMLTextAreaElement || e instanceof HTMLSelectElement;

/** Can this element be a consent choice? A checkbox, radio, option or label of one, or short text that isn't a field. */
function consentHolder(e: Element, name: string): boolean {
  if (e instanceof HTMLLabelElement) return !e.control || isCheckable(e.control);
  if (e instanceof HTMLInputElement) return isCheckable(e);
  if (e.matches(CONSENT_HOLDERS)) return true;
  return !isField(e) && norm(name).length <= CONSENT_TEXT && !e.querySelector(`${INTERACTIVE}, [role=listbox]`);   // not a group of choices
}

const isPassword = (e: Element): boolean => e instanceof HTMLInputElement && e.type === "password";

/** The words that name an element: its label, ARIA name, or own text. */
function nameOf(e: Element): string {
  const own = e instanceof HTMLElement ? norm(e.innerText || e.textContent) : "";
  const by = idText(e, "aria-labelledby");
  const labelled = e instanceof HTMLInputElement || e instanceof HTMLSelectElement || e instanceof HTMLTextAreaElement
    ? [...labelsOf(e)].map((l) => norm(l.innerText || l.textContent)).join(" ") : "";
  let single = "";
  if (e instanceof HTMLElement && e.matches("input, [role=checkbox], [role=radio], [role=switch]")) {
    try { single = singleLabel(e); } catch { /* no label to read */ }
  }
  return [own, by, labelled, single, e.getAttribute("aria-label") ?? ""].join(" ");
}

/** The text that makes a click an action of the page (a button's label, a link's words). */
function actionText(e: Element): string {
  if (e instanceof HTMLInputElement) {
    return /^(button|submit|reset|image)$/i.test(e.type) ? `${e.value} ${e.getAttribute("aria-label") ?? ""}` : e.getAttribute("aria-label") ?? "";
  }
  const own = e instanceof HTMLElement ? norm(e.innerText || e.textContent) : "";
  return `${own} ${e.getAttribute("aria-label") ?? ""} ${e.getAttribute("title") ?? ""}`;
}

/** Why `el` must not be acted on with `verb`, or null. */
function refusalFor(scope: Scope, el: HTMLElement, verb: FixAction["do"]): string | null {
  const eff = effective(el);
  const targets = eff === el ? [el] : [el, eff];
  for (const t of targets) if (!scope.inside(t)) return "outside this field";
  for (const t of targets) {
    if (isPassword(t)) return "password field";
    if (forbidden(t)) return "submit or next button";
  }
  for (const t of targets) {
    const stop = scope.inList(t) ? scope.listbox() : scope.container;
    for (const e of chain(t, stop)) {
      const name = nameOf(e);
      if (consentHolder(e, name) && CONSENT.test(name)) return "consent";
      if (verb === "type" || e.matches(VALUE_TEXT) || e instanceof HTMLSelectElement || e instanceof HTMLOptionElement) continue;
      const text = norm(actionText(e));
      if (text && (e.matches(INTERACTIVE) || text.length <= SHORT_TEXT) && ACTION.test(text)) return "leaves or submits the step";
    }
  }
  if (verb === "click" || verb === "choose") {
    for (const t of targets) {
      const a = t.closest("a[href]");
      if (a && !(scope.inList(a) || (scope.inList(t) && t.matches("[role=option]")))) return "link";
    }
  }
  return null;
}

function key(el: HTMLElement, k: string): void {
  for (const type of ["keydown", "keyup"]) {
    el.dispatchEvent(new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, composed: true }));
  }
}

/** The option whose text is `text`, in the field's own list or inside `root`. */
function optionFor(scope: Scope, root: Element, text: string): HTMLElement | null {
  const want = fold(text);
  const options = [...root.querySelectorAll<HTMLElement>("[role=option], option"),
    ...(scope.listbox()?.querySelectorAll<HTMLElement>("[role=option]") ?? [])];
  return options.find((o) => fold(o.innerText || o.textContent) === want && (o instanceof HTMLOptionElement || shown(o))) ?? null;
}

/** Runs one action; returns why it was skipped, or null when it ran. */
async function one(scope: Scope, a: FixAction, left: number): Promise<string | null> {
  if (a.do === "wait_for") {
    await waitFor(scope.container, () => scope.find(a.selector), waitMs(a, left));
    return null;
  }
  const el = scope.find(a.selector);
  if (a.do === "choose") {
    const hit = (el && optionFor(scope, el, a.text ?? "")) || optionFor(scope, scope.container, a.text ?? "");
    if (!hit) return `no option "${a.text ?? ""}"`;
    const why = refusalFor(scope, hit, "choose");
    if (why) return why;
    if (hit instanceof HTMLOptionElement) {
      const select = hit.closest("select");
      if (select && !hit.disabled) setSelect(select, [hit]);
    } else ours(() => press(hit, false));
    return null;
  }
  if (!el) return "no such element in this field";
  const why = refusalFor(scope, el, a.do);
  if (why) return why;
  if (a.do === "click") ours(() => press(el));
  else if (a.do === "key") { if (a.key) key(el, a.key); }
  else if (a.do === "type") {
    const v = a.text ?? "";
    if (el instanceof HTMLInputElement && /^(checkbox|radio|file|button|submit|reset|image)$/i.test(el.type)) return "not a text field";
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) { el.focus({ preventScroll: true }); setText(el as TextControl, v); }
    else if (el.isContentEditable) setEditable(el, v);
    else return "not a text field";
  }
  return null;
}

export async function runActions(container: Element, actions: FixAction[], field?: HTMLElement,
  budgetMs: number = ROUND_MS): Promise<RunResult> {
  const scope = new Scope(container, field);
  const end = Date.now() + budgetMs;
  const out: RunResult = { ran: [], skipped: [] };
  for (const a of actions) {
    const left = end - Date.now();
    let why: string | null;
    if (left <= 0) why = "round time limit";
    else {
      try { why = await one(scope, a, left); } catch (e) { why = `failed: ${String(e)}`; }
    }
    if (why) out.skipped.push({ action: a, why }); else out.ran.push(a);
    if (!why) await sleep(SETTLE_MS);
  }
  return out;
}
