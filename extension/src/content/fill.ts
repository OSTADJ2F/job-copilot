import type { Field, FillResult, FixAction, FixRequest, ItemResult, PlanItem, Source } from "../shared/types";
import { ROUND_MS, runActions } from "./actions";
import { norm, optionLabel } from "./labels";
import { outline, type OutlineColor } from "./mark";
import { scopeOf } from "./scope";
import { afterFrames, comboValue, deepAll, describedField, listboxOf } from "./snapshot";
import { checkValue, list, refusal, text, truthy, type Value } from "./verify";
import {
  CONSENT, choices, fieldElement, fold, groupMembers, inOurClick, matchText, setChecked, setCombo,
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
 * leave them alone. applyItems carries out a fill plan's items in one frame: never over a user's edit, never
 * re-typing a value that is already there, with field fix for what did not stick.
 */

const TEXT_KINDS = new Set(["text", "textarea", "email", "tel", "number", "date"]);
const NOT_EDITS = new Set(["Tab", "Shift", "Control", "Alt", "Meta", "Escape"]);   // moving around, not answering
const edited = new Set<string>();
let queue: Promise<unknown> = Promise.resolve();
let tracking = false;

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
    const no = refusal(field, el, value);
    if (no) return no === "refused" ? refused(id) : { id, ok: false, error: no };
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
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "select" && el instanceof HTMLSelectElement) {
    const wanted = el.multiple ? list(value) : [text(value)];
    const opts = choices(el);
    const picks = wanted.map((w) => matchText(opts.map((o) => o.text), w));
    if (picks.includes(-1)) return { id, ok: false, got: checkValue(field, el, value).got, error: "no matching option" };
    setSelect(el, picks.map((i) => opts[i]));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "radio") {
    const members = groupMembers(el, id);
    const i = matchText(members.map(optionLabel), text(value));
    if (i < 0) return { id, ok: false, got: checkValue(field, el, value).got, error: "no matching option" };
    setChecked(members[i], true);
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "checkbox_group") return fillGroup(field, el, list(value), settle);
  if (kind === "checkbox" && el instanceof HTMLInputElement) {
    setChecked(el, truthy(value));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  if (kind === "combobox") return fillCombo(id, el, text(value), settle);
  if (kind === "contenteditable") {
    setEditable(el, text(value));
    await settle();
    const r = checkValue(field, el, value);
    return readBack(id, r.got, r.ok);
  }
  return { id, ok: false, error: `cannot fill a ${kind} field here` };
}

/** Ticks exactly the wanted options, after checking every one exists (else nothing changes). A consent
 *  option is the user's alone: never ticked or unticked, and asking for it is refused. */
async function fillGroup(field: Field, el: HTMLElement, wanted: string[], settle: () => Promise<void>): Promise<FillResult> {
  const { id } = field;
  const members = groupMembers(el, id);
  const labels = members.map(optionLabel);
  const missing = wanted.find((w) => matchText(labels, w) < 0);
  if (missing !== undefined) return { id, ok: false, got: checkValue(field, el, wanted).got, error: `option not found: ${missing}` };
  const asked = new Set(wanted.map((w) => matchText(labels, w)));
  const consent = labels.map((l) => CONSENT.test(l));
  members.forEach((m, j) => { if (!consent[j]) setChecked(m, asked.has(j)); });
  await settle();
  const r = checkValue(field, el, wanted);
  if (consent.some((c, j) => c && asked.has(j))) return { id, ok: false, got: r.got, error: "refused" };
  return readBack(id, r.got, r.ok);
}

/** Picks an option, then reads what the combobox shows. ok only when it shows exactly the value; an
 *  option that merely starts like it is an "inexact pick". A combobox already showing the value is left alone. */
async function fillCombo(id: string, el: HTMLElement, want: string, settle: () => Promise<void>): Promise<FillResult> {
  const same = (s: string): boolean => fold(s) === fold(want);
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
const YES_NO = /^(yes|no|true|false)$/i;
type Target = FixRequest["target"];
export type Ask = (req: FixRequest) => Promise<FixAction[]>;

/** The words a click may carry for this field (its answer carriers): the target, the field's options, and
 *  both Yes and No for a checkbox (a boolean target) or a target that reads yes or no. */
function answerWords(field: Field, target: Target): string[] {
  const words = [...list(target), ...(field.options ?? [])];
  return field.kind === "checkbox" || list(target).some((w) => YES_NO.test(norm(w))) ? [...words, "Yes", "No"] : words;
}

/**
 * For a field whose value did not stick: asks (`ask`, injected: Claude through the helper) for a list of
 * actions given the widget's HTML, runs them inside its container (see scope.ts and actions.ts for what
 * they can reach) and reads the field back with fillField's own rule. At most two rounds; the field is
 * outlined `onOk` (default amber) when it shows the target, else red. `attempts` seeds what was already
 * tried; skipped actions and the reasons go to the next round. Refused before anything is asked, as in
 * fillField: password inputs, submit buttons, consent choices, an empty value.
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
  let got: unknown;
  try {
    const el = fieldElement(id);
    if (!el) return { id, ok: false, error: "not found" };
    const no = refusal(field, el, target, true);
    if (no) return no === "refused" ? refused(id) : { id, ok: false, error: no };
    const scope = scopeOf(field, el);
    const members = field.kind === "radio" || field.kind === "checkbox_group" ? groupMembers(el, id) : [];
    for (let round = 1; round <= FIX_ROUNDS; round++) {
      const actions = await ask({ field, html: scope.html, target, attempts: [...attempts] });
      if (!actions.length) { attempts.push(`round ${round}: no actions`); break; }
      const { skipped } = await runActions(scope.lookup, actions, el, ROUND_MS, { answers: answerWords(field, target), members, question: field.label });
      await afterFrames(el.ownerDocument.defaultView ?? window);
      const r = checkValue(field, el, target);
      got = r.got;
      if (r.ok) {
        outline(field, opts.onOk ?? "amber");
        return { id, ok: true, got };
      }
      const why = skipped.map((s) => `${JSON.stringify(s.action)} skipped: ${s.why}`).join("; ");
      attempts.push(`round ${round}: ${JSON.stringify(actions)}${why ? `; ${why}` : ""}; the field shows ${JSON.stringify(got)}`);
    }
  } catch (e) {
    outline(field, "red");
    return { id, ok: false, error: String(e) };
  }
  outline(field, "red");
  return { id, ok: false, got, error: "value did not stick" };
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

/** The user edited this field, or a field the page has since rendered again as this one (gone from the page,
 *  same kind, label and section: a step the user went back to). */
function userOwns(field: Field): boolean {
  if (edited.has(field.id)) return true;
  for (const id of edited) {
    const was = describedField(id);
    if (was && was.kind === field.kind && was.label === field.label && was.section === field.section && !fieldElement(id)) return true;
  }
  return false;
}

// ---- a fill plan's items

const STATED = new Set<Source | undefined>(["profile", "answers", "resume"]);
const NO_FIX = new Set(["refused", "not found", "no value"]);

/**
 * Carries out a fill plan's items in this frame (`fields`: the snapshot's descriptions; default: the latest
 * snapshot's). A field the user edited is never written, outlined or asked about again; a field already
 * showing the value is not written again. Filled fields are outlined green (stated) or amber (inferred,
 * drafted). A fill that did not stick goes to fixField when `ask` is given (at most its two rounds), else it
 * is outlined red, as is every ask_user field. Refused fields are outlined red; leave items are untouched.
 */
export async function applyItems(items: PlanItem[], opts: { ask?: Ask; fields?: Field[] } = {}): Promise<ItemResult[]> {
  const given = new Map((opts.fields ?? []).map((f) => [f.id, f]));
  const out: ItemResult[] = [];
  for (const item of items) out.push(await applyOne(item, given.get(item.id) ?? describedField(item.id), opts.ask));
  return out;
}

async function applyOne(item: PlanItem, field: Field | undefined, ask: Ask | undefined): Promise<ItemResult> {
  const { id } = item;
  if (item.action === "leave") return { id, state: "left" };
  if (!field || !fieldElement(id)) return { id, state: "failed", error: "not found" };
  if (userOwns(field)) return { id, state: "user" };
  if (item.action === "ask_user") {
    outline(field, "red");
    return { id, state: "ask" };
  }
  const value = item.value, color: OutlineColor = STATED.has(item.source) ? "green" : "amber";
  const el = fieldElement(id)!;
  if (!refusal(field, el, value) && checkValue(field, el, value).ok) {
    outline(field, color);
    return { id, state: "same" };
  }
  const r = await fillField(field, value);
  if (r.ok) {
    outline(field, color);
    return { id, state: "filled" };
  }
  if (r.error === "no value") return { id, state: "left" };
  if (ask && !NO_FIX.has(r.error ?? "") && !userOwns(field)) {
    const shown = r.got === undefined ? "" : `; the field shows ${JSON.stringify(r.got)}`;
    const fixed = await fixField(field, value!, ask, { onOk: color, attempts: [`fill: ${r.error}${shown}`] });
    return fixed.ok ? { id, state: "filled" } : { id, state: "failed", error: fixed.error ?? "value did not stick" };
  }
  if (r.error !== "not found") outline(field, "red");
  return { id, state: "failed", error: r.error ?? "value did not stick" };
}
