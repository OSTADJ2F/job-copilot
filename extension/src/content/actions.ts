import type { FixAction } from "../shared/types";
import { clean, norm, singleLabel } from "./labels";
import { deepAll, press, shown, waitFor } from "./snapshot";
import { CONSENT, fold, forbidden, ours, setEditable, setSelect, setText, type TextControl } from "./widgets";

/*
 * runActions carries out the short list of actions Claude planned for one stubborn field. Every selector is
 * resolved inside the field's container only (container.querySelector); the one exception is a selector
 * that names a [role=listbox] or [role=option], which may also match a popup elsewhere in the document
 * (open shadow roots included). An action is skipped, never failed, when its element is a submit / next /
 * continue / apply / send button, a password field, a consent-labelled checkbox, radio or option, a link
 * that would leave the page, or when its selector is invalid or matches nothing. Our own clicks run inside
 * ours(), so they never count as the user's edits.
 */

const POPUP = /\[\s*role\s*=\s*["']?(listbox|option)\b/i;
const OPTIONS = "[role=option], option";
const SETTLE_MS = 50;
const DEFAULT_WAIT_MS = 2000;
const MAX_WAIT_MS = 5000;
const STAYS = /^(#.*|javascript:\s*(void\(0\)|;)?)$/i;   // a link that never leaves the page

const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

/** The element for `sel`: inside the container; a popup selector also looks through the document. */
function resolve(container: Element, sel: string): HTMLElement | null {
  try {
    const inside = container.querySelector<HTMLElement>(sel);
    if (inside || !POPUP.test(sel)) return inside;
    const doc = container.ownerDocument;
    return doc.querySelector<HTMLElement>(sel) ?? deepAll(doc, sel)[0] ?? null;
  } catch {
    return null;   // an invalid selector
  }
}

const isPassword = (el: Element): boolean => el instanceof HTMLInputElement && el.type === "password";

function leavesPage(el: Element): boolean {
  const a = el.closest("a[href]");
  return !!a && !STAYS.test((a.getAttribute("href") ?? "").trim());
}

/** A checkbox, radio or option whose own label or text reads as consent. */
function consent(el: Element): boolean {
  if (el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")) {
    return CONSENT.test(clean(singleLabel(el))) || CONSENT.test(el.getAttribute("aria-label") ?? "");
  }
  if (el.matches("[role=option], [role=checkbox], [role=radio], [role=switch], option")) {
    return CONSENT.test(norm((el as HTMLElement).innerText || el.textContent) + " " + (el.getAttribute("aria-label") ?? ""));
  }
  return false;
}

const refuses = (el: Element): boolean => isPassword(el) || forbidden(el) || consent(el) || leavesPage(el);

function pickNative(opt: HTMLOptionElement): void {
  const select = opt.closest("select");
  if (select && !opt.disabled) setSelect(select, [opt]);
}

function choose(container: Element, scope: HTMLElement | null, text: string): void {
  const want = fold(text);
  const textOf = (o: HTMLElement): string => fold(o.innerText || o.textContent);
  const inside = [...(scope ?? container).querySelectorAll<HTMLElement>(OPTIONS)];
  const popups = deepAll(container.ownerDocument, "[role=option]").filter((o) => shown(o));
  const hit = [...inside, ...popups.filter((o) => !inside.includes(o))].find((o) => textOf(o) === want);
  if (!hit || refuses(hit)) return;
  if (hit instanceof HTMLOptionElement) pickNative(hit); else ours(() => press(hit, false));
}

function key(el: HTMLElement, k: string): void {
  for (const type of ["keydown", "keyup"]) {
    el.dispatchEvent(new KeyboardEvent(type, { key: k, bubbles: true, cancelable: true, composed: true }));
  }
}

async function one(container: Element, a: FixAction): Promise<void> {
  const el = resolve(container, a.selector);
  if (a.do === "wait_for") {
    const ms = Math.min(Math.max(0, a.timeout_ms ?? DEFAULT_WAIT_MS), MAX_WAIT_MS);
    await waitFor(container, () => resolve(container, a.selector), ms);
    return;
  }
  if (a.do === "choose") {
    choose(container, el, a.text ?? "");
    return;
  }
  if (!el || refuses(el)) return;
  if (a.do === "click") ours(() => press(el));
  else if (a.do === "key") { if (a.key) key(el, a.key); }
  else if (a.do === "type") {
    const v = a.text ?? "";
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
      if (el.type !== "checkbox" && el.type !== "radio") { el.focus({ preventScroll: true }); setText(el as TextControl, v); }
    } else if (el.isContentEditable) setEditable(el, v);
  }
}

export async function runActions(container: Element, actions: FixAction[]): Promise<void> {
  for (const a of actions) {
    try { await one(container, a); } catch { /* a failing action never stops the rest */ }
    await sleep(SETTLE_MS);
  }
}
