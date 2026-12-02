import type { FixAction } from "../shared/types";
import { idText, labelsOf, norm, singleLabel } from "./labels";
import { defaultScope } from "./scope";
import { listboxOf, press, shown, waitFor } from "./snapshot";
import { CONSENT, fold, forbidden, ours, setEditable, setSelect, setText, type TextControl } from "./widgets";

/*
 * runActions carries out the short list of actions Claude planned for one stubborn field.
 * Allowlist: an action may touch only (1) elements inside the field's roots (its widget root and labels,
 * or a group's options and their labels; see scope.ts) and (2) options inside the field's own listbox
 * (listboxOf the field element: aria-controls / aria-owns, or the one open list). Selectors are looked up in
 * `lookup`, and in that list, but looking something up grants nothing: the allowlist decides.
 * A click also reaches whatever the browser would activate for it: the nearest native control around the
 * hit (a button wrapping a span), or the control of the label the hit sits in (labels forward clicks, even
 * from a role=option div). Every such element must be allowed too, and none may be a password input, a
 * submit / image / reset control or a submit / next / continue / apply / send button, consent (a label,
 * ARIA name or text matching CONSENT), or leave or undo the step (back, cancel, delete, ...). Only an option
 * of the field's own list is exempt from the action-text rule: its text is a value. A link is never
 * clicked unless it is itself such an option. Typing goes only into a visible text input, textarea or
 * contenteditable. Skipped actions come back with the reason; nothing throws.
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
const NATIVE = "a[href], button, input, select, textarea, summary";
const INTERACTIVE = `${NATIVE}, [role=checkbox], [role=radio], [role=switch], [role=option], [role=button], [role=menuitem],`
  + " [role=link], [role=tab]";
const ACTION = /\b(submit|next|continue|apply|send|back|previous|cancel|delete|remove|withdraw|save and exit|save & exit|sign out|log ?out|discard)\b/i;
const CONSENT_HOLDERS = "label, input, option, [role=checkbox], [role=radio], [role=switch], [role=option]";
const KEYS = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "Escape", "Backspace", "Delete", "Tab", "Enter", " "]);
const NOT_TEXT =/^(checkbox|radio|file|button|submit|reset|image|hidden|password)$/i;

const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** How long a wait_for waits: its timeout (default 2 s), at most 5 s, and never past what is left of the round. */
export const waitMs = (a: FixAction, left: number): number =>
  Math.max(0, Math.min(a.timeout_ms ?? DEFAULT_WAIT_MS, MAX_WAIT_MS, left));

/** The words an element carries as an answer: its ARIA label, its own text, or its label's text. */
function answerTexts(e: Element): string[] {
  const labels = isField(e) ? labelsOf(e as HTMLElement).map((l) => l.innerText || l.textContent || "") : [];
  return [e.getAttribute("aria-label") ?? "", e instanceof HTMLElement ? e.innerText || e.textContent || "" : "", ...labels].map(fold);
}

class Reach {
  constructor(readonly lookup: Element, readonly roots: Element[], readonly own: Element[], readonly answers: Set<string>,
    readonly field?: HTMLElement) {}

  /** The field's own control, group option or label, or something inside one; or its combobox's wrapper. */
  ownPart(e: Element): boolean {
    if (this.own.some((o) => o === e || o.contains(e))) return true;
    const wrap = e.closest("[role=combobox]");
    return !!wrap && this.own.some((o) => wrap.contains(o));
  }

  /** What may be typed into or sent a key: the field's own control (not a label) or its combobox input. */
  ownControl(e: Element): boolean {
    return !(e instanceof HTMLLabelElement) && this.ownPart(e);
  }

  /** An option of the field's own list, when it is the closest interactive thing to `e` (nothing nested in it). */
  listChoice(e: Element): boolean {
    const o = this.listOption(e);
    return !!o && e.closest(INTERACTIVE) === o;
  }

  /** Inside the widget root, with its own visible text or label equal to an answer: a Yes button, a choice chip. */
  carriesAnswer(e: Element): boolean {
    return this.roots.some((r) => r.contains(e)) && answerTexts(e).some((t) => t && this.answers.has(t));
  }

  /** The field's own list of options, while one is open. */
  listbox(): Element | null {
    try { return this.field ? listboxOf(this.field) : null; } catch { return null; }
  }

  /** The option of the field's own list that `e` is, or is inside. */
  listOption(e: Element): Element | null {
    const o = e.closest("[role=option]");
    return o && this.listbox()?.contains(o) ? o : null;
  }

  /** May a click land on `e`: the field's own parts, its list's options, or an element carrying the answer. */
  allowed(e: Element): boolean {
    return this.ownPart(e) || this.listChoice(e) || this.carriesAnswer(e);
  }

  /** The first element matching `sel` in `lookup` (itself included) or the own list; an allowed one first. */
  find(sel: string): HTMLElement | null {
    try {
      const seen: HTMLElement[] = [];
      for (const scope of [this.lookup, this.listbox()]) {
        if (!scope) continue;
        if (scope.matches(sel)) seen.push(scope as HTMLElement);
        seen.push(...scope.querySelectorAll<HTMLElement>(sel));
      }
      return seen.find((e) => this.allowed(e)) ?? seen[0] ?? null;
    } catch {
      return null;   // an invalid selector
    }
  }

  /** The element whose boundary an ancestor walk from `t` stops at (excluded). */
  stop(t: Element): Element | null {
    return this.roots.find((r) => r.contains(t)) ?? this.listbox();
  }
}

/** Interactive in the browser's own sense: a label click stops at one. Not a hidden input, a bare summary or an ARIA role. */
const interactive = (e: Element): boolean => (e instanceof HTMLInputElement && e.type !== "hidden") || e instanceof HTMLButtonElement
  || e instanceof HTMLSelectElement || e instanceof HTMLTextAreaElement || e instanceof HTMLDetailsElement
  || (e instanceof HTMLAnchorElement && e.hasAttribute("href"));

/** Everything a click on `el` activates: the hit, every native control around it (a summary included, to be
 *  safe), and the control of its label unless something truly interactive lies between them. */
function activated(el: HTMLElement): HTMLElement[] {
  const out = [el];
  for (let a = el.parentElement; a; a = a.parentElement) if (interactive(a) || a.tagName === "SUMMARY") out.push(a);
  const label = el.closest("label");
  if (label?.control) {
    let blocked = false;
    for (let e: Element | null = el; e && e !== label; e = e.parentElement) blocked ||= interactive(e);
    if (!blocked) out.push(label.control);
  }
  return out;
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

const isPassword = (e: Element): boolean => e instanceof HTMLInputElement && e.type === "password";
const isCheckable = (e: Element | null): boolean => e instanceof HTMLInputElement && /^(checkbox|radio)$/i.test(e.type);
const isField = (e: Element): boolean => e instanceof HTMLInputElement || e instanceof HTMLTextAreaElement || e instanceof HTMLSelectElement;

/** Can this element be a consent choice? A checkbox, radio, option or label of one, or short text that isn't a field. */
function consentHolder(e: Element, name: string): boolean {
  if (e instanceof HTMLLabelElement) return !e.control || isCheckable(e.control);
  if (e instanceof HTMLInputElement) return isCheckable(e);
  if (e.matches(CONSENT_HOLDERS)) return true;
  return !isField(e) && norm(name).length <= CONSENT_TEXT && !e.querySelector(`${INTERACTIVE}, [role=listbox]`);   // not a group of choices
}

/** The words that name an element: its label, ARIA name, or own text. */
function nameOf(e: Element): string {
  const own = e instanceof HTMLElement ? norm(e.innerText || e.textContent) : "";
  const by = idText(e, "aria-labelledby");
  const labelled = isField(e) ? labelsOf(e as HTMLElement).map((l) => norm(l.innerText || l.textContent)).join(" ") : "";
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
function refusalFor(reach: Reach, el: HTMLElement, verb: FixAction["do"]): string | null {
  const clicks = verb === "click" || verb === "choose";
  const targets = clicks ? activated(el) : [el];
  if (clicks) {
    for (const t of targets) if (!reach.allowed(t)) return "not the field, its options or the answer";
  } else if (!reach.ownControl(el)) return "not the field itself";
  for (const t of targets) {
    if (isPassword(t)) return "password field";
    if (forbidden(t)) return "submit, reset or next button";
  }
  for (const t of targets) {
    const option = reach.listOption(t);
    for (const e of chain(t, reach.stop(t))) {
      const name = nameOf(e);
      if (consentHolder(e, name) && CONSENT.test(name)) return "consent";
      if (verb === "type" || option || e instanceof HTMLSelectElement || e instanceof HTMLOptionElement) continue;
      const text = norm(actionText(e));
      if (text && (e.matches(INTERACTIVE) || text.length <= SHORT_TEXT) && ACTION.test(text)) return "leaves or submits the step";
    }
  }
  if (verb === "click" || verb === "choose") {
    for (const t of targets) {
      const a = t.closest("a[href]");
      if (a && !(a.matches("[role=option]") && reach.listOption(a))) return "link";
    }
  }
  return null;
}

function key(el: HTMLElement, k: string): void {
  for (const type of ["keydown", "keyup"]) {
    el.dispatchEvent(new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, composed: true }));
  }
}

/** The allowed option whose text is `text`: in the field's own list, or inside `root` / the roots. */
function optionFor(reach: Reach, root: Element | null, text: string): HTMLElement | null {
  const want = fold(text);
  const from = (scope: Element | null, sel: string): HTMLElement[] => scope ? [...scope.querySelectorAll<HTMLElement>(sel)] : [];
  const options = [...from(root, "[role=option], option"), ...reach.roots.flatMap((r) => from(r, "[role=option], option")),
    ...from(reach.listbox(), "[role=option]")];
  return options.find((o) => reach.allowed(o) && fold(o.innerText || o.textContent) === want && (o instanceof HTMLOptionElement || shown(o))) ?? null;
}

/** Runs one action; returns why it was skipped, or null when it ran. */
async function one(reach: Reach, a: FixAction, left: number): Promise<string | null> {
  if (a.do === "wait_for") {
    await waitFor(reach.lookup, () => reach.find(a.selector), waitMs(a, left));
    return null;
  }
  const el = reach.find(a.selector);
  if (a.do === "choose") {
    const hit = optionFor(reach, el, a.text ?? "");
    if (!hit) return `no option "${a.text ?? ""}" in this field`;
    const why = refusalFor(reach, hit, "choose");
    if (why) return why;
    if (hit instanceof HTMLOptionElement) {
      const select = hit.closest("select");
      if (select && !hit.disabled) setSelect(select, [hit]);
    } else ours(() => press(hit, false));
    return null;
  }
  if (!el) return "no such element in this field";
  const why = refusalFor(reach, el, a.do);
  if (why) return why;
  if (a.do === "click") ours(() => press(el));
  else if (a.do === "key") {
    const k = a.key === "Space" ? " " : a.key ?? "";
    if (!KEYS.has(k) && !(k.length === 1 && k !== " ")) return "key not allowed";
    const lb = reach.listbox();
    if ((k === "Enter" || k === " ") && !(lb && shown(lb))) return "Enter and Space need an open list";
    key(el, k);
  }
  else if (a.do === "type") {
    if (!shown(el)) return "not visible";
    const v = a.text ?? "";
    if (el instanceof HTMLInputElement && NOT_TEXT.test(el.type)) return "not a text field";
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) { el.focus({ preventScroll: true }); setText(el as TextControl, v); }
    else if (el.isContentEditable) setEditable(el, v);
    else return "not a text field";
  }
  return null;
}

export interface RunOptions {
  /** The widget root and labels (default: computed from the field). Elements carrying an answer are looked for here only. */
  roots?: Element[];
  /** The field's own elements (default: the field and its labels). */
  own?: Element[];
  /** The values a click may carry: the target and the field's options. */
  answers?: string[];
}

/** `lookup` is where selectors are looked up; `field` is the field's element. */
export async function runActions(lookup: Element, actions: FixAction[], field?: HTMLElement,
  budgetMs: number = ROUND_MS, opts: RunOptions = {}): Promise<RunResult> {
  const dflt = field ? defaultScope(field) : { roots: [], own: [] };
  const reach = new Reach(lookup, opts.roots ?? dflt.roots, opts.own ?? dflt.own, new Set((opts.answers ?? []).map(fold)), field);
  const end = Date.now() + budgetMs;
  const out: RunResult = { ran: [], skipped: [] };
  for (const a of actions) {
    const left = end - Date.now();
    let why: string | null;
    if (left <= 0) why = "round time limit";
    else {
      try { why = await one(reach, a, left); } catch (e) { why = `failed: ${String(e)}`; }
    }
    if (why) out.skipped.push({ action: a, why }); else out.ran.push(a);
    if (!why) await sleep(SETTLE_MS);
  }
  return out;
}
