import type { Field, FillResult, FixAction, FixRequest, PlanItem } from "../shared/types";
import { runActions } from "./actions";
import { clean, norm, optionLabel, singleLabel } from "./labels";
import { outline, type OutlineColor } from "./mark";
import { afterFrames, comboValue, deepAll, listboxOf } from "./snapshot";
import {
  CONSENT, choices, fieldElement, fold, forbidden, groupMembers, inOurClick, matchText, readSelect, setChecked, setCombo,
  setEditable, setSelect, setText,
} from "./widgets";

/*
 * fillField writes one planned value into its field, waits for the page to settle, and reads the value
 * back: `ok` is true only when the page shows exactly the target (case and spacing aside). Never touched
 * (error "refused"): password inputs, submit-type and submit/next/continue/apply/send buttons, and a
 * consent-labelled choice of any kind: checkbox, group option, radio, select or combobox option (in a
 * checkbox group the other options are still set). An empty value ("", or [] for a single-value field)
 * touches nothing.
 * trackUserEdits records the fields the user typed into, clicked or used the keyboard on, so a refill can
 * leave them alone.
 */

type Value = PlanItem["value"];

const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "number", "date"]);
const NOT_EDITS = new Set(["Tab", "Shift", "Control", "Alt", "Meta", "Escape"]);   // moving around, not answering
const edited = new Set<string>();
let queue: Promise<unknown> = Promise.resolve();
let tracking = false;

const text = (v: Value): string => (Array.isArray(v) ? v.join(", ") : String(v));
const list = (v: Value): string[] => (Array.isArray(v) ? v : [String(v)]);
const truthy = (v: Value): boolean => v === true || /^(true|yes|on|checked)$/i.test(String(v));
/** No value to write: missing, blank, or (for a single-value field) an empty list. [] for a multi-value
 *  field means "none of them". */
const empty = (v: Value, multi: boolean): boolean => v === undefined || v === null
  || (Array.isArray(v) ? !multi && !v.some((s) => norm(s)) : typeof v === "string" && !norm(v));
const refused = (id: string): FillResult => ({ id, ok: false, error: "refused" });
const readBack = (id: string, got: unknown, ok: boolean): FillResult =>
  ok ? { id, ok, got } : { id, ok, got, error: "value did not stick" };

/** Fills one field and reads it back. Calls run one at a time, so two comboboxes never fight over focus. */
export function fillField(field: Field, value: Value): Promise<FillResult> {
  const run = queue.then(() => fillOne(field, value));
  queue = run.catch(() => undefined);   // one failing fill never blocks the next
  return run;
}

async function fillOne(field: Field, value: Value): Promise<FillResult> {
  const { id } = field;
  try {
    const el = fieldElement(id);
    if (!el) return { id, ok: false, error: "not found" };
    if ((el instanceof HTMLInputElement && el.type === "password") || forbidden(el)) return refused(id);
    const multi = field.kind === "checkbox_group" || (el instanceof HTMLSelectElement && el.multiple);
    if (empty(value, multi)) return { id, ok: false, error: "no value" };
    return await byKind(field, el, value);
  } catch (e) {
    return { id, ok: false, error: String(e) };
  }
}

async function byKind(field: Field, el: HTMLElement, value: Value): Promise<FillResult> {
  const { id, kind } = field;
  const settle = (): Promise<void> => afterFrames(el.ownerDocument.defaultView ?? window);
  if (TEXT_KINDS.has(kind) && (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
    setText(el, text(value));
    await settle();
    return readBack(id, el.value, el.value === text(value));
  }
  if (kind === "select" && el instanceof HTMLSelectElement) {
    const wanted = el.multiple ? list(value) : [text(value)];
    const read = (): string | string[] => (el.multiple ? readSelect(el) : readSelect(el)[0] ?? "");
    const opts = choices(el);
    const picks = wanted.map((w) => matchText(opts.map((o) => o.text), w));
    if (picks.includes(-1)) return { id, ok: false, got: read(), error: "no matching option" };
    const chosen = picks.map((i) => opts[i]);
    if (chosen.some((o) => CONSENT.test(o.text))) return refused(id);
    setSelect(el, chosen);
    await settle();
    const got = readSelect(el);
    return readBack(id, read(), got.length === wanted.length && wanted.every((w) => got.some((g) => fold(g) === fold(w))));
  }
  if (kind === "radio") {
    const members = groupMembers(el, id);
    const labels = members.map(optionLabel);
    const read = (): string | null => labels[members.findIndex((m) => m.checked)] ?? null;
    const i = matchText(labels, text(value));
    if (i < 0) return { id, ok: false, got: read(), error: "no matching option" };
    if (CONSENT.test(labels[i])) return refused(id);
    setChecked(members[i], true);
    await settle();
    return readBack(id, read(), members[i].checked);
  }
  if (kind === "checkbox_group") return fillGroup(id, el, list(value), settle);
  if (kind === "checkbox" && el instanceof HTMLInputElement) {
    if (CONSENT.test(field.label) || CONSENT.test(clean(singleLabel(el)))) return refused(id);
    const on = truthy(value);
    setChecked(el, on);
    await settle();
    return readBack(id, el.checked, el.checked === on);
  }
  if (kind === "combobox") return fillCombo(id, el, text(value), settle);
  if (kind === "contenteditable") {
    setEditable(el, text(value));
    await settle();
    const got = norm(el.innerText);
    return readBack(id, got, got === norm(text(value)));
  }
  return { id, ok: false, error: `cannot fill a ${kind} field here` };
}

/** Ticks exactly the wanted options, after checking every one exists (else nothing changes). A consent
 *  option is the user's alone: never ticked or unticked, and asking for it is refused. */
async function fillGroup(id: string, el: HTMLElement, wanted: string[], settle: () => Promise<void>): Promise<FillResult> {
  const members = groupMembers(el, id);
  const labels = members.map(optionLabel);
  const got = (): string[] => labels.filter((_, j) => members[j].checked);
  const missing = wanted.find((w) => matchText(labels, w) < 0);
  if (missing !== undefined) return { id, ok: false, got: got(), error: `option not found: ${missing}` };
  const asked = new Set(wanted.map((w) => matchText(labels, w)));
  const consent = labels.map((l) => CONSENT.test(l));
  members.forEach((m, j) => { if (!consent[j]) setChecked(m, asked.has(j)); });
  await settle();
  if (consent.some((c, j) => c && asked.has(j))) return { id, ok: false, got: got(), error: "refused" };
  return readBack(id, got(), members.every((m, j) => consent[j] || m.checked === asked.has(j)));
}

/** Picks an option, then reads what the combobox shows. ok only when it shows exactly the value; an
 *  option that merely starts like it is an "inexact pick". A combobox already showing the value is left alone. */
async function fillCombo(id: string, el: HTMLElement, want: string, settle: () => Promise<void>): Promise<FillResult> {
  const same = (s: string): boolean => fold(s) === fold(want);
  if (CONSENT.test(want)) return refused(id);
  if (same(comboValue(el))) return { id, ok: true, got: comboValue(el) };
  const { outcome, picked } = await setCombo(el, want);
  await settle();
  const got = comboValue(el);
  const fail = (error: string): FillResult => ({ id, ok: false, got, error });
  if (outcome === "refused") return fail("refused");
  if (outcome === "ambiguous") return fail("ambiguous option");
  if (outcome === "unpicked") return fail("no matching option");   // whatever text the box holds
  if (outcome === "no popup") return same(got) ? { id, ok: true, got } : fail("no matching option");
  if (same(got) && same(picked)) return { id, ok: true, got };
  return fold(got) === fold(picked) ? fail(`inexact pick: ${got}`) : fail("value did not stick");
}

// ---- field fix

const FIX_ROUNDS = 2;
const HTML_CAP = 8000;
type Target = FixRequest["target"];
type Ask = (req: FixRequest) => Promise<FixAction[]>;

/** What the field shows, as a list of values: the selected / checked / typed text. */
function shownValues(field: Field, el: HTMLElement): string[] {
  if (el instanceof HTMLSelectElement) return readSelect(el);
  if (field.kind === "radio" || field.kind === "checkbox_group") {
    return groupMembers(el, field.id).filter((m) => m.checked).map(optionLabel);
  }
  if (el instanceof HTMLInputElement && el.type === "checkbox") return [String(el.checked)];
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) return [el.value];
  if (field.kind === "combobox") return [comboValue(el)];
  return [norm(el.innerText)];
}

/** Exactly the target (case and spacing aside): the same rule as fillField's read-back. */
function showsTarget(field: Field, el: HTMLElement, target: Target): boolean {
  const got = shownValues(field, el).map(fold);
  const want = (field.kind === "checkbox" ? [String(truthy(target))] : list(target)).map(fold);
  return got.length === want.length && want.every((w) => got.includes(w));
}

/** The nearest ancestor holding more than one child: the widget's whole markup, label and trigger included. */
function containerOf(el: HTMLElement): HTMLElement {
  let c = el.parentElement;
  while (c && c.children.length < 2 && c.parentElement) c = c.parentElement;
  return c ?? el;
}

/**
 * For a field whose value did not stick: asks (`ask`, injected: Claude through the helper) for a list of
 * actions given the widget's HTML, runs them inside its container and reads the field back. At most two
 * rounds; the field is outlined `onOk` (default amber) when it shows the target, else red. `attempts` seeds
 * what was already tried. Refused, as in fillField: password inputs, submit-type and submit/next buttons,
 * consent values.
 */
export function fixField(field: Field, target: Target, ask: Ask,
  opts: { attempts?: string[]; onOk?: OutlineColor } = {}): Promise<FillResult> {
  const run = queue.then(() => fixOne(field, target, ask, opts));
  queue = run.catch(() => undefined);
  return run;
}

async function fixOne(field: Field, target: Target, ask: Ask, opts: { attempts?: string[]; onOk?: OutlineColor }): Promise<FillResult> {
  const { id } = field;
  const attempts = [...(opts.attempts ?? [])];
  let got: string[] | undefined;
  try {
    const el = fieldElement(id);
    if (!el) return { id, ok: false, error: "not found" };
    if ((el instanceof HTMLInputElement && el.type === "password") || forbidden(el) || list(target).some((t) => CONSENT.test(t))) {
      return refused(id);
    }
    const container = containerOf(el);
    for (let round = 1; round <= FIX_ROUNDS; round++) {
      const actions = await ask({ field, html: container.outerHTML.slice(0, HTML_CAP), target, attempts: [...attempts] });
      if (!actions.length) { attempts.push(`round ${round}: no actions`); break; }
      await runActions(container, actions);
      await afterFrames(el.ownerDocument.defaultView ?? window);
      got = shownValues(field, el);
      if (showsTarget(field, el, target)) {
        outline(field, opts.onOk ?? "amber");
        return { id, ok: true, got: got.length === 1 ? got[0] : got };
      }
      attempts.push(`round ${round}: ${JSON.stringify(actions)}; the field shows ${JSON.stringify(got)}`);
    }
  } catch (e) {
    outline(field, "red");
    return { id, ok: false, error: String(e) };
  }
  outline(field, "red");
  return { id, ok: false, got: got && got.length === 1 ? got[0] : got, error: "value did not stick" };
}

// ---- user edits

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

/** Starts recording trusted input, change, click and keydown events on fields and their popups (once per
 *  frame). Tab, modifier keys and Escape don't count. Events fired inside one of our own clicks are ours. */
export function trackUserEdits(): void {
  if (tracking) return;
  tracking = true;
  const note = (e: Event): void => {
    if (!e.isTrusted || inOurClick() || (e instanceof KeyboardEvent && NOT_EDITS.has(e.key))) return;
    const id = fieldOf(e);
    if (id) edited.add(id);
  };
  for (const type of ["input", "change", "click", "keydown"]) document.addEventListener(type, note, true);
}

export const userEdited = (id: string): boolean => edited.has(id);
