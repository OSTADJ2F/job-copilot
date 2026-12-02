import type { FixAction } from "../shared/types";
import { idText, labelsOf, norm, optionLabel, singleLabel } from "./labels";
import { Bounds, isControl, within } from "./scope";
import { press, shown, waitFor } from "./snapshot";
import { CONSENT, fold, forbidden, ours, setEditable, setSelect, setText, type TextControl } from "./widgets";

/*
 * runActions carries out the short list of actions Claude planned for one stubborn field. What an action
 * may touch is the allowlist in scope.ts (Bounds): the field's own parts, the options of its own listbox,
 * and answer carriers in its widget root. A selector is looked up only there (own listbox, own parts, answer
 * carriers, in that order); matching nothing there, the action is skipped as "not part of this field".
 * A click is sent to the own part or option its hit is plain content of, and also reaches whatever the
 * browser activates for it: every native control around it, and the control of every label around it
 * unless something truly interactive lies in between. Every one of those must be allowed too, and none may
 * be a password input, a submit / image / reset control or a submit / next / continue / apply / send
 * button, consent (a label, ARIA name or text matching CONSENT), or leave or undo the step (back, cancel,
 * delete, ...). Only a target that IS an option of the field's own list is exempt from the action-text rule:
 * its text is a value. An answer carrier is also refused when consent is named in the field's question or
 * anywhere from it up to its widget root, and an option when its own list asks for consent. A link is never
 * clicked unless it is itself such an option whose href stays on the page (a fragment, none, or a
 * javascript: no-op). Typing and keys go only to the field element: typing when it
 * is a visible, enabled, editable text field; keys from a short list, Enter and Space only while its own
 * list is open. Nothing at all is done for a field whose own question asks for consent.
 * Skipped actions come back with the reason; nothing throws. Our own clicks run inside ours(), so they never
 * count as the user's edits.
 */

export interface Skipped { action: FixAction; why: string }
export interface RunResult { ran: FixAction[]; skipped: Skipped[] }

export const ROUND_MS = 15000;
const DEFAULT_WAIT_MS = 2000;
const MAX_WAIT_MS = 5000;
const SETTLE_MS = 50;
const SHORT_TEXT = 60;
const CONSENT_TEXT = 80;
const NOT_OURS = "not part of this field";
const ACTION = /\b(submit|next|continue|apply|send|back|previous|cancel|delete|remove|withdraw|save and exit|save & exit|sign out|log ?out|discard)\b/i;
const CONSENT_HOLDERS = "label, input, option, [role=checkbox], [role=radio], [role=switch], [role=option]";
const KEYS = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "Escape", "Backspace", "Delete", "Tab", "Enter", " "]);
const PRINTABLE = /^[^\p{C}\s]$/u;   // one visible character: no control, format or whitespace character
const NOT_TEXT = /^(checkbox|radio|file|button|submit|reset|image|hidden|password)$/i;
/** An href that leaves the page where it is: none, a fragment, or a javascript: no-op. */
const STAYS = /^\s*(#.*|javascript:\s*(void\s*\(\s*0\s*\)|;)?\s*;?\s*)?$/i;

const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** How long a wait_for waits: its timeout (default 2 s), at most 5 s, and never past what is left of the round. */
export const waitMs = (a: FixAction, left: number): number =>
  Math.max(0, Math.min(a.timeout_ms ?? DEFAULT_WAIT_MS, MAX_WAIT_MS, left));

/** Interactive in the browser's own sense: a label click stops at one. Not a hidden input, a bare summary or an ARIA role. */
const interactive = (e: Element): boolean => (e instanceof HTMLInputElement && e.type !== "hidden") || e instanceof HTMLButtonElement
  || e instanceof HTMLSelectElement || e instanceof HTMLTextAreaElement || e instanceof HTMLDetailsElement
  || (e instanceof HTMLAnchorElement && e.hasAttribute("href"));

/** Everything a click on `el` activates: the hit, every native control around it (a summary included, to be
 *  safe), and the control of every label around it unless something truly interactive lies between them
 *  (a nested label does not stop the outer one here, to be safe). */
function activated(el: Element): Element[] {
  const out = [el];
  for (let a = el.parentElement; a; a = a.parentElement) if (interactive(a) || a.tagName === "SUMMARY") out.push(a);
  let blocked = false;
  for (let e: Element | null = el; e; e = e.parentElement) {
    if (e instanceof HTMLLabelElement && !blocked && e.control && !out.includes(e.control)) out.push(e.control);
    blocked ||= interactive(e);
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
  return !isField(e) && norm(name).length <= CONSENT_TEXT && ![...e.querySelectorAll("*")].some(isControl);   // not a group of choices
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

/** Why a click (or choose) landing on `el` must not happen, or null. */
function clickRefusal(b: Bounds, el: Element): string | null {
  const targets = activated(el);
  for (const t of targets) if (!b.allowed(t)) return "reaches beyond this field";
  for (const t of targets) {
    if (isPassword(t)) return "password field";
    if (forbidden(t)) return "submit, reset or next button";
  }
  for (const t of targets) {
    const choice = b.listChoice(t);
    const why = textRefusal(b, t, choice === t);
    if (why) return why;
    if (choice && b.listAsksConsent()) return "consent";
    if (!choice && !b.ownPartOf(t) && b.consentAround(t)) return "consent";   // an answer carrier
  }
  for (const t of targets) {
    const a = t.closest("a[href]");
    if (a && !(b.listChoice(a) === a && STAYS.test(a.getAttribute("href") ?? ""))) return "link";
  }
  return null;
}

/** Consent or a step-leaving action named by `t` or the elements above it, up to its stop. `option`: `t` is
 *  an option of the field's own list, whose text is a value. */
function textRefusal(b: Bounds, t: Element, option: boolean, typing = false): string | null {
  for (const e of chain(t, b.stop(t))) {
    const name = nameOf(e);
    if (consentHolder(e, name) && CONSENT.test(name)) return "consent";
    if (typing || option || e instanceof HTMLSelectElement || e instanceof HTMLOptionElement) continue;
    const text = norm(actionText(e));
    if (text && (isControl(e) || text.length <= SHORT_TEXT) && ACTION.test(text)) return "leaves or submits the step";
  }
  return null;
}

/** The option `text` names, in order: the own list's options, the field's own <option>s, a group's inputs, the
 *  root's answer carriers (a control first). */
function optionFor(b: Bounds, text: string): HTMLElement | null {
  const want = fold(text);
  if (!want) return null;
  const same = (e: Element): boolean => fold(e instanceof HTMLElement ? e.innerText || e.textContent : e.textContent) === want;
  const lb = b.listbox();
  const list = lb ? [...lb.querySelectorAll<HTMLElement>("[role=option]")].filter((o) => b.listChoice(o) === o && shown(o) && same(o)) : [];
  const select = b.field instanceof HTMLSelectElement ? [...b.field.options].filter((o) => !o.disabled && same(o)) : [];
  const group = b.members.filter((m) => m instanceof HTMLInputElement && fold(optionLabel(m)) === want);
  const carriers = within(b.root(), "*").filter((e): e is HTMLElement =>
    e instanceof HTMLElement && b.carrier(e) && b.carries(e, new Set([want])) && shown(e));
  return list[0] ?? select[0] ?? group[0] ?? carriers.find(isControl) ?? carriers[0] ?? null;
}

function key(el: Element, k: string): void {
  for (const type of ["keydown", "keyup"]) {
    el.dispatchEvent(new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, composed: true }));
  }
}

/** Types into the field: a visible, enabled, editable text input, textarea or contenteditable. */
function typeInto(el: HTMLElement, v: string): string | null {
  if (!shown(el)) return "not visible";
  if (el.matches(":disabled") || el.getAttribute("aria-disabled") === "true") return "disabled";
  if (((el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && el.readOnly) || el.getAttribute("aria-readonly") === "true") {
    return "read-only";
  }
  if (el instanceof HTMLInputElement && NOT_TEXT.test(el.type)) return "not a text field";
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) { el.focus({ preventScroll: true }); setText(el as TextControl, v); }
  else if (el.isContentEditable) setEditable(el, v);
  else return "not a text field";
  return null;
}

/** Runs one action; returns why it was skipped, or null when it ran. */
async function one(b: Bounds, lookup: Element, a: FixAction, left: number): Promise<string | null> {
  const sel = a.selector;
  try { lookup.matches(sel); } catch { return "bad selector"; }
  if (a.do === "wait_for") return await waitFor(lookup, () => b.find(sel, "wait_for"), waitMs(a, left)) ? null : NOT_OURS;
  if (a.do === "type" || a.do === "key") {
    const el = b.find(sel, a.do);
    if (!(el instanceof HTMLElement)) return b.find(sel, "click") ? "typing and keys go to the field itself only" : NOT_OURS;
    if (isPassword(el) || forbidden(el)) return isPassword(el) ? "password field" : "submit, reset or next button";
    const why = textRefusal(b, el, false, a.do === "type");
    if (why) return why;
    if (a.do === "type") return typeInto(el, a.text ?? "");
    const k = a.key === "Space" ? " " : a.key ?? "";
    if (!KEYS.has(k) && !PRINTABLE.test(k)) return "key not allowed";
    const lb = b.listbox();
    if ((k === "Enter" || k === " ") && !(lb && shown(lb))) return "Enter and Space need an open list";
    key(el, k);
    return null;
  }
  const found = b.find(sel, a.do);
  if (!found) return NOT_OURS;
  if (a.do === "choose") {
    const hit = optionFor(b, a.text ?? "");
    if (!hit) return `no option "${a.text ?? ""}" in this field`;
    const why = clickRefusal(b, hit);
    if (why) return why;
    if (hit instanceof HTMLOptionElement && b.field instanceof HTMLSelectElement) setSelect(b.field, [hit]);
    else ours(() => press(hit, false));
    return null;
  }
  const t = b.target(found);
  const why = clickRefusal(b, t);
  if (why) return why;
  if (t instanceof HTMLElement) ours(() => press(t));
  return null;
}

export interface RunOptions {
  /** The words a click may carry (answer carriers): the target, the field's options, Yes and No for a yes/no question. */
  answers?: string[];
  /** A radio or checkbox group's inputs, when `field` is the group's anchor. */
  members?: HTMLElement[];
  /** The field's label as the snapshot read it. A question asking for consent is never acted on. */
  question?: string;
}

/** `lookup` is watched by wait_for (it grants nothing); `field` is the field's element: without one, nothing is touched. */
export async function runActions(lookup: Element, actions: FixAction[], field?: HTMLElement,
  budgetMs: number = ROUND_MS, opts: RunOptions = {}): Promise<RunResult> {
  const answers = new Set((opts.answers ?? []).map(fold).filter(Boolean));
  const b = new Bounds(field ?? null, answers, opts.members ?? [], opts.question ?? "");
  const consent = b.asksConsent();
  const end = Date.now() + budgetMs;
  const out: RunResult = { ran: [], skipped: [] };
  for (const a of actions) {
    const left = end - Date.now();
    let why: string | null;
    if (consent) why = "the question asks for consent";
    else if (left <= 0) why = "round time limit";
    else {
      try { why = await one(b, lookup, a, left); } catch (e) { why = `failed: ${String(e)}`; }
    }
    if (why) out.skipped.push({ action: a, why }); else out.ran.push(a);
    if (!why) await sleep(SETTLE_MS);
  }
  return out;
}
